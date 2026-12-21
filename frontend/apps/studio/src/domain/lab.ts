export const depths = ['system', 'd2', 'd1', 'd0'] as const
export type Depth = (typeof depths)[number]
export type Fragment = { id: string; name: string; body: string; depth: Depth; active: boolean }
export type Variant = { model: string; temperature: number; topP: number; max: number; parts: Fragment[] }
export type Segment = {
  role: 'system' | 'user' | 'assistant'
  text: string
  name: string
  id: string
  depth?: Depth
  tokens: number
}
export const estimate = (text: string) =>
  Math.ceil([...text].reduce((n, c) => n + (c.charCodeAt(0) > 255 ? 1.2 : 0.32), 0))
export function assemble(parts: Fragment[], history: [string, string][], input: string) {
  const rows: Segment[] = []
  function push(role: Segment['role'], text: string, name: string, id: string, depth?: Depth) {
    rows.push({ role, text, name, id, depth, tokens: estimate(text) + 4 })
  }
  const inject = (d: Depth) =>
    parts
      .filter((p) => p.active && p.depth === d && p.body.trim())
      .forEach((p) => push('system', p.body, p.name, p.id, d))
  inject('system')
  history.forEach(([user, answer], i) => {
    if (history.length - i === 2) inject('d2')
    if (history.length - i === 1) inject('d1')
    push('user', user, '历史输入', 'u' + i)
    push('assistant', answer, '角色回复', 'a' + i)
  })
  inject('d0')
  push('user', input, '当前输入', 'last')
  return rows
}
export function usage(rows: Segment[], previous: Segment[]) {
  let matching = true,
    total = 0,
    prefix = 0
  rows.forEach((row, i) => {
    total += row.tokens
    matching = matching && row.text === previous[i]?.text && row.role === previous[i]?.role
    if (matching) prefix += row.tokens
  })
  const cached = Math.floor(prefix / 32) * 32
  return { total, cached, hit: (100 * cached) / total }
}
