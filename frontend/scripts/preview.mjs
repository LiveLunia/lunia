import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const distDir = path.join(rootDir, 'dist')
const port = Number(process.env.LUNIA_PREVIEW_PORT ?? 4182)
const host = '127.0.0.1'

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.txt': 'text/plain; charset=utf-8',
}

if (!fs.existsSync(path.join(distDir, 'index.html'))) {
  console.error('Missing production SPA build in frontend/dist/index.html. Run `pnpm build` first.')
  process.exit(1)
}

function sendFile(res, filePath, immutable = false) {
  const ext = path.extname(filePath).toLowerCase()
  res.statusCode = 200
  res.setHeader('Content-Type', MIME[ext] ?? 'application/octet-stream')
  res.setHeader('Cache-Control', immutable ? 'public, max-age=31536000, immutable' : 'no-cache')
  fs.createReadStream(filePath).pipe(res)
}

function resolveSafe(base, relPath) {
  const normalized = path.normalize(relPath).replace(/^(\.\.(\/|\\|$))+/, '')
  const candidate = path.join(base, normalized)
  return candidate.startsWith(base) ? candidate : null
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url ?? '/', `http://${host}:${port}`)
  const pathname = decodeURIComponent(url.pathname)

  if (pathname.startsWith('/api/')) {
    res.statusCode = 501
    res.setHeader('Content-Type', 'application/json; charset=utf-8')
    res.end(JSON.stringify({ code: 'NOT_CONNECTED', message: 'Static preview server does not mount FastAPI.' }))
    return
  }

  // Exact static file lookup (/fonts/*, /assets/*)
  const direct = resolveSafe(distDir, pathname.replace(/^\/+/, ''))
  if (direct && fs.existsSync(direct) && fs.statSync(direct).isFile()) {
    const immutable = pathname.startsWith('/fonts/') || pathname.startsWith('/assets/')
    sendFile(res, direct, immutable)
    return
  }

  // Unified SPA fallback -> dist/index.html (/, /prompts, /config, /runtime, /plugins, /login, /studio/*)
  sendFile(res, path.join(distDir, 'index.html'), false)
})

server.listen(port, host, () => {
  console.log(
    `\n  Lunia Unified Production Static Preview (FastAPI-compatible SPA)\n` +
      `  - WebUI:            http://${host}:${port}/\n` +
      `  - Login:            http://${host}:${port}/login\n` +
      `  - Studio Graph:     http://${host}:${port}/studio/graph\n` +
      `  - Studio Lab:       http://${host}:${port}/studio/lab\n` +
      `  - Studio Benchmark: http://${host}:${port}/studio/benchmark\n`,
  )
})
