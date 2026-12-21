import { reactive, ref, watch } from 'vue'

export type Workspace = 'graph' | 'lab' | 'benchmark'
export const workspace = ref<Workspace>('graph')
export const studioEmbedded = ref(false)

let workspaceNavigator: ((next: Workspace) => void) | null = null
let noticeHandler: ((message: string) => void) | null = null

export function setStudioEmbedded(embedded: boolean) {
  studioEmbedded.value = embedded
}

export function setWorkspaceNavigator(fn: ((next: Workspace) => void) | null) {
  workspaceNavigator = fn
}

export function setNoticeHandler(fn: ((message: string) => void) | null) {
  noticeHandler = fn
}

export function openWorkspace(next: Workspace) {
  workspace.value = next
  workspaceNavigator?.(next)
}

const params = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : null
const hasStorage = typeof localStorage !== 'undefined'
export const dark = ref(hasStorage && localStorage.getItem('lunia.theme') === 'graphite')
if (typeof document !== 'undefined') {
  watch(
    dark,
    (isDark) => {
      const mode = isDark ? 'graphite' : 'lunia'
      document.documentElement.dataset.theme = mode
      if (hasStorage) localStorage.setItem('lunia.theme', mode)
    },
    { immediate: true },
  )
}

export const notice = ref('')
let timer = 0
export function notify(message: string) {
  if (noticeHandler) {
    noticeHandler(message)
    return
  }
  notice.value = message
  clearTimeout(timer)
  timer = window.setTimeout(() => (notice.value = ''), 2700)
}

export function stash(key: string, value: unknown) {
  if (!hasStorage) return false
  try {
    localStorage.setItem('lunia.' + key, JSON.stringify(value))
    return true
  } catch {
    notify('本地存储空间不足，未能保存')
    return false
  }
}
export function restore<T>(key: string, fallback: T): T {
  if (!hasStorage) return fallback
  const raw = localStorage.getItem('lunia.' + key)
  return raw ? JSON.parse(raw) : fallback
}
export const clone = <T>(data: T): T => JSON.parse(JSON.stringify(data))
export const models = ['DeepSeek V3.2', 'Qwen3 32B', 'Gemini 2.5 Flash']
export const prompts = ['小鸽子 v3.2', '小鸽子 v3.1', '克制表达 v2.0']
export const graphNames = reactive([
  '傲娇生成器',
  '表情包管理器',
  '群聊命令路由',
  '快反应与慢理解',
  '长链路压力测试',
  ...restore<string[]>('files', []),
])
const initialGraphParam = Number(params?.get('graph'))
export const graphId = ref(
  Number.isInteger(initialGraphParam) && initialGraphParam >= 0 && initialGraphParam < graphNames.length
    ? initialGraphParam
    : 0,
)
export const openKeys = ref(false)
export const labInput = ref('外面下雨了，你有带伞吗？')
