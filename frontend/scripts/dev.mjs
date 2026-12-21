import { spawn } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const webuiPort = process.env.LUNIA_WEBUI_PORT ?? '5182'

console.log(
  `\n  Lunia Frontend Unified SPA\n` +
    `  - WebUI:            http://127.0.0.1:${webuiPort}/\n` +
    `  - Studio Graph:     http://127.0.0.1:${webuiPort}/studio/graph\n` +
    `  - Studio Lab:       http://127.0.0.1:${webuiPort}/studio/lab\n` +
    `  - Studio Benchmark: http://127.0.0.1:${webuiPort}/studio/benchmark\n` +
    `  - Standalone Studio dev: pnpm dev:studio\n`,
)

const env = { ...process.env, LUNIA_WEBUI_PORT: webuiPort }
const child =
  process.platform === 'win32'
    ? spawn('cmd.exe', ['/d', '/s', '/c', 'pnpm --filter @lunia/webui dev'], {
        cwd: rootDir,
        env,
        stdio: 'inherit',
      })
    : spawn('pnpm', ['--filter', '@lunia/webui', 'dev'], {
        cwd: rootDir,
        env,
        stdio: 'inherit',
      })

let shuttingDown = false
function shutdown(exitCode = 0) {
  if (shuttingDown) return
  shuttingDown = true
  if (!child.killed && child.pid) {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(child.pid), '/t', '/f'], { stdio: 'ignore' })
    } else {
      child.kill('SIGTERM')
    }
  }
  setTimeout(() => process.exit(exitCode), 150)
}

child.on('exit', (code) => {
  if (!shuttingDown) process.exit(code ?? 0)
})

process.on('SIGINT', () => shutdown(0))
process.on('SIGTERM', () => shutdown(0))
