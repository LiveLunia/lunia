export type Policy = '独占' | '并行' | '旁听' | '兜底'
export interface Rule {
  name: string
  event: string
  priority: number
  enabled: boolean
  policy: Policy
  pattern: string
  source?: number
}
export const events = ['chat.message', 'chat.poke', 'chat.recall', 'actor.idle', 'sticker.select', 'custom']
export const policies: Policy[] = ['独占', '并行', '旁听', '兜底']
export function arbitrate(rules: Rule[], event: string, message: string) {
  let consumed = false,
    outputs = 0
  const conflicts: string[] = []
  const errors: string[] = []
  const routes = [...rules]
    .sort((a, b) => b.priority - a.priority)
    .map((rule) => {
      let status = '未订阅'
      let match = true
      if (rule.pattern)
        try {
          match = new RegExp(rule.pattern, 'i').test(message)
        } catch {
          match = false
          if (rule.enabled) errors.push(rule.name + ' 的正则无效')
        }
      if (!rule.enabled) status = '已停用'
      else if (rule.event === event) {
        if (!match) status = '过滤'
        else if (rule.policy === '旁听') status = '仅观察'
        else if (consumed || (outputs && rule.policy === '兜底')) status = '已让行'
        else {
          if (rule.policy === '独占') consumed = true
          outputs++
          status = '派发'
        }
      }
      return { rule, status }
    })
  if (outputs > 1)
    conflicts.push(
      '同一事件将触发 ' + outputs + ' 路输出，可能重复响应。提高专用规则的优先级并改为独占可避免竞争。',
    )
  if (!outputs) conflicts.push('本次事件没有输出接管者。')
  return { routes, conflicts, errors }
}
