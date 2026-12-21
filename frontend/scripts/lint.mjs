import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const errors = []

function walk(dir, exts) {
  const out = []
  if (!fs.existsSync(dir)) return out
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (['node_modules', 'dist', '.vite', '.test-results'].includes(entry.name)) continue
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      out.push(...walk(full, exts))
    } else if (exts.some((ext) => entry.name.endsWith(ext))) {
      out.push(full)
    }
  }
  return out
}

function rel(file) {
  return path.relative(rootDir, file).replace(/\\/g, '/')
}

// 1. Vue Flow dependency isolation: strictly restricted to apps/studio
const nonStudioFiles = [
  ...walk(path.join(rootDir, 'apps/webui/src'), ['.ts', '.vue', '.css']),
  ...walk(path.join(rootDir, 'packages'), ['.ts', '.vue', '.css']),
]
for (const file of nonStudioFiles) {
  const content = fs.readFileSync(file, 'utf8')
  if (content.includes('@vue-flow/')) {
    errors.push(`[vue-flow-isolation] ${rel(file)} imports @vue-flow/* outside apps/studio`)
  }
}

const webuiPkg = JSON.parse(fs.readFileSync(path.join(rootDir, 'apps/webui/package.json'), 'utf8'))
for (const depGroup of ['dependencies', 'devDependencies']) {
  for (const dep of Object.keys(webuiPkg[depGroup] ?? {})) {
    if (dep.startsWith('@vue-flow/')) {
      errors.push(`[vue-flow-isolation] apps/webui/package.json must not depend on ${dep}`)
    }
  }
}

// 2. WebUI & packages/ui design invariants (no capsule pill mixing, no hardcoded colors in Vue files)
const uiVueFiles = [
  ...walk(path.join(rootDir, 'apps/webui/src'), ['.vue']),
  ...walk(path.join(rootDir, 'packages/ui/src'), ['.vue']),
]
const colorPattern = /#[0-9a-fA-F]{3,8}\b|rgba?\s*\(/
for (const file of uiVueFiles) {
  const content = fs.readFileSync(file, 'utf8')
  if (/\brounded-full\b/.test(content)) {
    errors.push(`[design-radius] ${rel(file)} uses forbidden rounded-full capsule class`)
  }
  if (/text-\[var\(--font-size-/.test(content)) {
    errors.push(`[tailwind-v4-fontsize] ${rel(file)} must use text-[length:var(--font-size-...)]`)
  }
  const lines = content.split(/\r?\n/)
  lines.forEach((line, idx) => {
    if (colorPattern.test(line) && !line.trim().startsWith('//') && !line.trim().startsWith('<!--')) {
      errors.push(`[design-token] ${rel(file)}:${idx + 1} contains hardcoded color value`)
    }
  })
}

// 3. Cross-app isolation (Path 2):
//    - apps/studio must never import apps/webui or @lunia/webui
//    - apps/webui must never reach into apps/studio/src directly
//    - apps/webui may only statically import @lunia/studio/shell; all view subpaths must be dynamic import()
for (const file of walk(path.join(rootDir, 'apps/studio/src'), ['.ts', '.vue', '.css'])) {
  const content = fs.readFileSync(file, 'utf8')
  if (content.includes('apps/webui') || content.includes('@lunia/webui')) {
    errors.push(`[app-boundary] ${rel(file)} directly imports from @lunia/webui`)
  }
}

const lazyStudioSubpaths = ['@lunia/studio/graph', '@lunia/studio/lab', '@lunia/studio/benchmark', '@lunia/studio/keys-dialog']
for (const file of walk(path.join(rootDir, 'apps/webui/src'), ['.ts', '.vue', '.css'])) {
  const content = fs.readFileSync(file, 'utf8')
  if (content.includes('apps/studio')) {
    errors.push(`[app-boundary] ${rel(file)} reaches into apps/studio filesystem path directly`)
  }
  for (const subpath of lazyStudioSubpaths) {
    const staticImportRe = new RegExp(`from\\s+['"]${subpath.replace('/', '\\/')}['"]`)
    if (staticImportRe.test(content)) {
      errors.push(`[lazy-boundary] ${rel(file)} must dynamically import('${subpath}') rather than static import`)
    }
  }
}

// 4. Studio shell light-weight boundary: shell & session stores must never import @vue-flow/* or mocks/graphs
const studioShellFiles = [
  'apps/studio/src/entries/shell.ts',
  'apps/studio/src/stores/studio.ts',
  'apps/studio/src/stores/layout.ts',
  'apps/studio/src/stores/graphSession.ts',
  'apps/studio/src/stores/nodeDisplay.ts',
  'apps/studio/src/directives/fill.ts',
  'apps/studio/src/commands/keyboard.ts',
]
for (const relFile of studioShellFiles) {
  const full = path.join(rootDir, relFile)
  if (!fs.existsSync(full)) continue
  const content = fs.readFileSync(full, 'utf8')
  if (content.includes('@vue-flow/') || content.includes('mocks/graphs')) {
    errors.push(`[studio-shell-isolation] ${relFile} must remain lightweight and never import @vue-flow/* or mocks/graphs`)
  }
}

// 5. packages/ui must not depend on app-specific Pinia stores, Vue Router, CodeMirror, or Vue Flow
const uiPkgPath = path.join(rootDir, 'packages/ui/package.json')
if (fs.existsSync(uiPkgPath)) {
  const uiPkg = JSON.parse(fs.readFileSync(uiPkgPath, 'utf8'))
  const forbidden = ['pinia', 'vue-router', '@vue-flow/core', '@codemirror/view', 'yaml']
  for (const dep of Object.keys(uiPkg.dependencies ?? {})) {
    if (forbidden.includes(dep)) {
      errors.push(`[package-boundary] packages/ui must not depend on ${dep}`)
    }
  }
}

// 6. Offline font hygiene: forbid external Google Fonts links in HTML/CSS
const offlineFiles = [
  path.join(rootDir, 'apps/webui/index.html'),
  path.join(rootDir, 'apps/studio/index.html'),
  ...walk(path.join(rootDir, 'packages/theme/src'), ['.css']),
  ...walk(path.join(rootDir, 'apps/webui/src'), ['.css']),
  ...walk(path.join(rootDir, 'apps/studio/src'), ['.css']),
]
for (const file of offlineFiles) {
  if (!fs.existsSync(file)) continue
  const content = fs.readFileSync(file, 'utf8')
  if (/fonts\.googleapis\.com|fonts\.gstatic\.com/.test(content)) {
    errors.push(`[offline-fonts] ${rel(file)} references external Google Fonts`)
  }
}

// 7. Runtime route hygiene: forbid hardcoded dev server origins in client src/
const clientSrcFiles = [
  ...walk(path.join(rootDir, 'apps/webui/src'), ['.ts', '.vue']),
  ...walk(path.join(rootDir, 'apps/studio/src'), ['.ts', '.vue']),
  ...walk(path.join(rootDir, 'packages'), ['.ts', '.vue']),
]
for (const file of clientSrcFiles) {
  const content = fs.readFileSync(file, 'utf8')
  if (/127\.0\.0\.1:(?:5173|5182)|localhost:(?:5173|5182)/.test(content)) {
    errors.push(`[hardcoded-dev-origin] ${rel(file)} hardcodes a dev server host/port`)
  }
}

// 8. Studio CSS scope hygiene: Studio stylesheets imported into unified SPA must scope rules under .studio-scope
const studioScopedCssFiles = [
  'apps/studio/src/styles/theme.css',
  'apps/studio/src/styles/base.css',
  'apps/studio/src/graph/nodes.css',
  'apps/studio/src/lab/lab.css',
  'apps/studio/src/benchmark/benchmark.css',
  'packages/theme/src/studio-bridge.css',
]
for (const relCss of studioScopedCssFiles) {
  const full = path.join(rootDir, relCss)
  if (!fs.existsSync(full)) continue
  const stripped = fs.readFileSync(full, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
  let depth = 0
  let inKeyframes = false
  let keyframeDepth = 0
  let selectorBuf = ''
  for (let i = 0; i < stripped.length; i++) {
    const ch = stripped[i]
    if (ch === '{') {
      const header = selectorBuf.trim()
      selectorBuf = ''
      if (header.startsWith('@keyframes')) {
        inKeyframes = true
        keyframeDepth = depth
      } else if (!inKeyframes && header && !header.startsWith('@')) {
        const parts = []
        let paren = 0
        let cur = ''
        for (const c of header) {
          if (c === '(') paren++
          else if (c === ')') paren = Math.max(0, paren - 1)
          if (c === ',' && paren === 0) {
            if (cur.trim()) parts.push(cur.trim())
            cur = ''
          } else {
            cur += c
          }
        }
        if (cur.trim()) parts.push(cur.trim())
        for (const sel of parts) {
          if (!sel.includes('.studio-scope')) {
            errors.push(`[studio-css-scope] ${relCss} has unscoped selector "${sel}"`)
          }
        }
      }
      depth++
    } else if (ch === '}') {
      depth = Math.max(0, depth - 1)
      if (inKeyframes && depth <= keyframeDepth) inKeyframes = false
      selectorBuf = ''
    } else if (ch === ';') {
      if (depth === 0) selectorBuf = ''
      else selectorBuf = ''
    } else {
      if (depth === 0 || (!inKeyframes && depth === 1)) {
        selectorBuf += ch
      }
    }
  }
}

if (errors.length > 0) {
  console.error(`Lunia frontend lint failed with ${errors.length} issue(s):\n`)
  for (const err of errors) console.error(`  - ${err}`)
  process.exit(1)
}

console.log(
  `Lunia frontend lint passed (${nonStudioFiles.length} shared/webui files, ${uiVueFiles.length} UI Vue components verified).`,
)
