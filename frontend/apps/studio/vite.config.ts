import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import { luniaFontsPlugin } from '@lunia/theme/vite-fonts-plugin.mjs'

const studioPort = Number(process.env.LUNIA_STUDIO_PORT ?? 5173)

function rootToStudioRedirect(): Plugin {
  return {
    name: 'lunia-studio-root-redirect',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        if (req.url === '/' || req.url?.startsWith('/?')) {
          const query = req.url.includes('?') ? req.url.slice(req.url.indexOf('?')) : ''
          res.statusCode = 302
          res.setHeader('Location', `/studio/${query}`)
          res.end()
          return
        }
        next()
      })
    },
  }
}

export default defineConfig({
  base: '/studio/',
  plugins: [vue(), luniaFontsPlugin({ emit: true }), rootToStudioRedirect()],
  server: {
    host: '127.0.0.1',
    port: studioPort,
    strictPort: true,
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
})
