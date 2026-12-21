import { onActivated, onBeforeUnmount, onDeactivated, onMounted } from 'vue'

/**
 * Runs activate/deactivate hooks reliably in both unified SPA routes (mount/unmount)
 * and standalone Studio KeepAlive mode (activated/deactivated) without duplicate calls.
 */
export function useWorkspaceLifecycle(onEnter: () => void, onLeave?: () => void) {
  let active = false

  const enter = () => {
    if (active) return
    active = true
    onEnter()
  }

  const leave = () => {
    if (!active) return
    active = false
    onLeave?.()
  }

  onMounted(enter)
  onActivated(enter)
  onDeactivated(leave)
  onBeforeUnmount(leave)
}
