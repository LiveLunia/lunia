import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'
import { luniaFontsPlugin } from '@lunia/theme/vite-fonts-plugin.mjs'

const webuiPort = Number(process.env.LUNIA_WEBUI_PORT ?? 5182)
const apiTarget = process.env.LUNIA_API_TARGET

export default defineConfig({
  base: '/',
  define: {
    __LUNIA_PROXY_API__: JSON.stringify(Boolean(apiTarget)),
  },
  plugins: [vue(), tailwindcss(), luniaFontsPlugin({ emit: true })],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: webuiPort,
    strictPort: true,
    proxy: apiTarget
      ? {
          '/api': {
            target: apiTarget,
            changeOrigin: true,
            ws: true,
          },
        }
      : undefined,
  },
  build: {
    outDir: '../../dist',
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          const norm = id.replace(/\\/g, '/')
          if (norm.includes('/@vue-flow/') || norm.includes('@vue-flow+')) return 'vue-flow'
          if (norm.includes('node_modules/@lezer/')) return 'lezer'
          if (norm.includes('node_modules/@codemirror/') || norm.includes('node_modules/codemirror')) return 'codemirror'
          if (norm.includes('node_modules/reka-ui')) return 'reka-ui'
          if (norm.includes('node_modules/lucide-vue-next')) return 'lucide'
          if (norm.includes('node_modules/yaml')) return 'yaml'
          if (norm.includes('node_modules/vue') || norm.includes('node_modules/pinia')) return 'vue-vendor'
        },
      },
    },
  },
})
