export function estimateTokens(text: string): number {
  if (!text) return 0
  let cjk = 0
  let ascii = 0
  for (const ch of text) {
    const code = ch.charCodeAt(0)
    if (code >= 0x4e00 && code <= 0x9fff) cjk += 1
    else ascii += 1
  }
  return Math.max(1, Math.ceil(cjk * 0.72 + ascii * 0.27))
}

export function formatUptime(seconds: number): string {
  if (seconds <= 0) return '已停止'
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  if (h > 0) return `${h} 小时 ${String(m).padStart(2, '0')} 分`
  if (m > 0) return `${m} 分 ${String(s).padStart(2, '0')} 秒`
  return `${s} 秒`
}

export function formatClock(date = new Date()): string {
  const pad = (n: number, len = 2) => String(n).padStart(len, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}.${pad(date.getMilliseconds(), 3)}`
}

export function formatShortClock(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

export function cloneDeep<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export interface DiffLine {
  type: 'same' | 'add' | 'remove'
  oldLine: number | null
  newLine: number | null
  text: string
}

export function computeLineDiff(beforeText: string, afterText: string): DiffLine[] {
  const a = beforeText.split('\n')
  const b = afterText.split('\n')
  const m = a.length
  const n = b.length

  const dp: number[][] = Array.from({ length: m + 1 }, () => Array<number>(n + 1).fill(0))
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      if (a[i] === b[j]) dp[i][j] = dp[i + 1][j + 1] + 1
      else dp[i][j] = Math.max(dp[i + 1][j], dp[i][j + 1])
    }
  }

  const out: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      out.push({ type: 'same', oldLine: i + 1, newLine: j + 1, text: a[i] })
      i++
      j++
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ type: 'remove', oldLine: i + 1, newLine: null, text: a[i] })
      i++
    } else {
      out.push({ type: 'add', oldLine: null, newLine: j + 1, text: b[j] })
      j++
    }
  }
  while (i < m) {
    out.push({ type: 'remove', oldLine: i + 1, newLine: null, text: a[i] })
    i++
  }
  while (j < n) {
    out.push({ type: 'add', oldLine: null, newLine: j + 1, text: b[j] })
    j++
  }
  return out
}

export interface ReadableLlmBlock {
  kind: 'intent' | 'perceive' | 'observation' | 'speech' | 'poke' | 'divider' | 'text'
  label?: string
  content: string
}

export function formatReadableLlmOutput(raw: string): ReadableLlmBlock[] {
  if (!raw.trim()) return []
  const blocks: ReadableLlmBlock[] = []

  let source = raw.trim()
  if (source.startsWith('{') && source.endsWith('}')) {
    try {
      const parsed = JSON.parse(source) as { content?: string; choices?: Array<{ message?: { content?: string } }> }
      const extracted = parsed.content ?? parsed.choices?.[0]?.message?.content
      if (typeof extracted === 'string' && extracted.trim()) source = extracted
    } catch {
      // keep raw
    }
  }

  const tokenRegex =
    /(---[^\n]*---|<(intent|speech|poke|pokeself|perceive|observation)(?:\/>|>([\s\S]*?)<\/\2>))/g
  let cursor = 0
  let match: RegExpExecArray | null

  const labelMap: Record<string, string> = {
    intent: '意图',
    perceive: '查看媒体',
    observation: '视觉观察',
    speech: '回复',
    poke: '戳一戳',
    pokeself: '戳自己',
  }

  while ((match = tokenRegex.exec(source)) !== null) {
    const gap = source.slice(cursor, match.index).trim()
    if (gap) blocks.push({ kind: 'text', content: gap })
    const full = match[1]
    if (full.startsWith('---')) {
      blocks.push({ kind: 'divider', content: full.replace(/^---\s*|\s*---$/g, '') })
    } else {
      const tag = match[2]
      const kind = tag === 'pokeself' ? 'poke' : (tag as ReadableLlmBlock['kind'])
      const body = (match[3] ?? '（动作触发）').replace(/^\n+|\n+$/g, '')
      blocks.push({ kind, label: labelMap[tag] ?? tag, content: body })
    }
    cursor = match.index + full.length
  }

  const tail = source.slice(cursor).trim()
  if (tail) blocks.push({ kind: 'text', content: tail })
  return blocks
}

export async function copyText(text: string): Promise<boolean> {
  if (!text) return false
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // fallback
  }
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(area)
    return ok
  } catch {
    return false
  }
}
