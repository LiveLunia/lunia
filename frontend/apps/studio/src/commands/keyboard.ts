import { reactive } from 'vue'
import { openKeys, restore, stash, workspace, type Workspace } from '../stores/studio'

export const commands = {
  search: ['搜索节点', 'Shift+A'],
  pie: ['节点轮盘', 'N'],
  edit: ['操作轮盘', 'Q'],
  view: ['视图轮盘', 'V'],
  palette: ['命令搜索', 'Ctrl+K'],
  all: ['全选', 'A'],
  none: ['取消选择', 'Alt+A'],
  box: ['两点框选', 'B'],
  up: ['选择上游', 'Shift+ArrowLeft'],
  down: ['选择下游', 'Shift+ArrowRight'],
  focus: ['聚焦选中', 'F'],
  fit: ['显示全部', 'Shift+F'],
  zoomIn: ['放大', '='],
  zoomOut: ['缩小', '-'],
  actual: ['实际大小', '1'],
  move: ['移动 · X / Y 锁轴', 'G'],
  duplicate: ['创建副本', 'Shift+D'],
  copy: ['复制', 'Ctrl+C'],
  paste: ['粘贴', 'Ctrl+V'],
  group: ['封装子图', 'Ctrl+G'],
  unpack: ['解散子图', 'Ctrl+Alt+G'],
  enter: ['进入或退出子图', 'Tab'],
  frame: ['加入 Frame', 'Ctrl+J'],
  unframe: ['移出 Frame', ''],
  rename: ['重命名', 'F2'],
  mute: ['禁用或恢复', 'M'],
  fold: ['折叠或展开', 'H'],
  unused: ['隐藏空闲端口', 'Ctrl+H'],
  swap: ['交换连线', 'Alt+S'],
  cut: ['删除并保留连接', 'Ctrl+X'],
  remove: ['删除', 'Delete'],
  arrange: ['自动整理', 'Shift+L'],
  alignX: ['左对齐', ''],
  alignY: ['顶部对齐', ''],
  spread: ['水平分布', ''],
  preview: ['预览输出', 'P'],
  map: ['导航图', ''],
  inspector: ['属性面板', 'I'],
  toolbox: ['画布工具栏', 'T'],
  undo: ['撤销', 'Ctrl+Z'],
  redo: ['重做', 'Ctrl+Shift+Z'],
  save: ['保存草稿', 'Ctrl+S'],
  plugins: ['插件与调度', ''],
  run: ['运行实验', 'Ctrl+Enter'],
  single: ['运行所选', 'Shift+Enter'],
  pause: ['暂停或继续', 'Space'],
  debug: ['调试或继续', 'F5'],
  stop: ['停止运行', 'Shift+F5'],
  break: ['切换断点', 'F9'],
  step: ['单步执行', 'F10'],
  into: ['进入子图调试', 'F11'],
  keys: ['快捷键设置', 'F1'],
  cancel: ['取消', 'Escape'],
} as const
export type Cmd = keyof typeof commands
export const ids = Object.keys(commands) as Cmd[]
export const defaults = Object.fromEntries(ids.map((id) => [id, commands[id][1]])) as Record<Cmd, string>
export const keys = reactive(restore('keys', { ...defaults }))
export const gestures = reactive(
  restore('mouse', {
    pan: 'Alt+左键',
    cut: 'Ctrl+右键',
    relay: 'Shift+右键',
    lazy: 'Alt+右键',
    preview: 'Ctrl+Shift+左键',
  }),
)
export const saveKeys = () => {
  stash('keys', keys)
  stash('mouse', gestures)
}
export const handlers: Partial<Record<Workspace, (cmd: Cmd | undefined, e: KeyboardEvent) => boolean>> = {}
export function chord(e: KeyboardEvent | MouseEvent, base?: string) {
  const code = (e as KeyboardEvent).code ?? ''
  const key =
    base ??
    code
      .replace(/^(Key|Digit|Numpad)/, '')
      .replace('Equal', '=')
      .replace('Minus', '-')
  return [e.ctrlKey || e.metaKey ? 'Ctrl' : '', e.altKey ? 'Alt' : '', e.shiftKey ? 'Shift' : '', key]
    .filter(Boolean)
    .join('+')
}
export function dispatchKey(e: KeyboardEvent) {
  if (e.defaultPrevented || e.isComposing) return
  if (openKeys.value) {
    if (e.code === 'Escape') openKeys.value = false
    return
  }
  const input =
    e.target instanceof HTMLElement && e.target.closest('input,textarea,select,[contenteditable="true"]')
  if (input && e.code !== 'Escape') return
  if (input && e.code === 'Escape') {
    ;(e.target as HTMLElement).blur()
    return
  }
  const name = chord(e)
  const cmd =
    ids.find((k) => keys[k] === name) ??
    ({ 'Ctrl+A': 'all', Backspace: 'remove', Home: 'fit' } as Record<string, Cmd>)[name]
  if (cmd === 'keys') {
    e.preventDefault()
    openKeys.value = true
    return
  }
  if (e.repeat && cmd) {
    e.preventDefault()
    return
  }
  if (handlers[workspace.value]?.(cmd, e)) e.preventDefault()
}
