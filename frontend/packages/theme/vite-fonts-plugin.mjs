import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const fontsDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'fonts')

const MIME_TYPES = {
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.otf': 'font/otf',
  '.txt': 'text/plain; charset=utf-8',
}

/**
 * Serves packages/theme/fonts/* under /fonts/* during Vite dev & preview,
 * and optionally emits them once into dist/fonts/ during production build.
 */
export function luniaFontsPlugin({ emit = true } = {}) {
  let outDir = 'dist'

  const serveFonts = (req, res, next) => {
    const rawUrl = req.url ?? ''
    const cleanPath = rawUrl.split('?')[0]
    if (!cleanPath.startsWith('/fonts/')) return next()

    const fileName = path.basename(decodeURIComponent(cleanPath.slice('/fonts/'.length)))
    const filePath = path.join(fontsDir, fileName)
    if (!filePath.startsWith(fontsDir) || !fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
      return next()
    }

    const ext = path.extname(fileName).toLowerCase()
    res.setHeader('Content-Type', MIME_TYPES[ext] ?? 'application/octet-stream')
    res.setHeader('Cache-Control', 'public, max-age=31536000, immutable')
    fs.createReadStream(filePath).pipe(res)
  }

  return {
    name: 'lunia-shared-fonts',
    configResolved(config) {
      outDir = path.resolve(config.root, config.build.outDir)
    },
    configureServer(server) {
      server.middlewares.use(serveFonts)
    },
    configurePreviewServer(server) {
      server.middlewares.use(serveFonts)
    },
    closeBundle() {
      if (!emit || !fs.existsSync(fontsDir)) return
      const targetDir = path.join(outDir, 'fonts')
      fs.mkdirSync(targetDir, { recursive: true })
      for (const entry of fs.readdirSync(fontsDir, { withFileTypes: true })) {
        if (!entry.isFile()) continue
        fs.copyFileSync(path.join(fontsDir, entry.name), path.join(targetDir, entry.name))
      }
    },
  }
}
