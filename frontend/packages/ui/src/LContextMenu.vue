<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

export interface ContextMenuItem {
  id: string
  label: string
  shortcut?: string
  danger?: boolean
  disabled?: boolean
  dividerBefore?: boolean
  run: () => void
}

const props = defineProps<{
  open: boolean
  x: number
  y: number
  items: ContextMenuItem[]
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
}>()

const menuEl = ref<HTMLDivElement | null>(null)
const pos = ref({ left: 0, top: 0 })

async function updatePos() {
  pos.value = { left: props.x, top: props.y }
  await nextTick()
  const el = menuEl.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  const pad = 12
  pos.value = {
    left: Math.min(Math.max(pad, props.x), Math.max(pad, window.innerWidth - rect.width - pad)),
    top: Math.min(Math.max(pad, props.y), Math.max(pad, window.innerHeight - rect.height - pad)),
  }
}

watch(
  () => [props.open, props.x, props.y] as const,
  ([isOpen]) => {
    if (isOpen) void updatePos()
  },
  { immediate: true },
)

function close() {
  emit('update:open', false)
}

function selectItem(item: ContextMenuItem) {
  if (item.disabled) return
  close()
  item.run()
}

function onKey(e: KeyboardEvent) {
  if (props.open && e.key === 'Escape') {
    e.preventDefault()
    close()
  }
}

function onPointer(e: PointerEvent) {
  if (!props.open) return
  if (menuEl.value && e.target instanceof Node && menuEl.value.contains(e.target)) return
  close()
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  window.addEventListener('pointerdown', onPointer, true)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('pointerdown', onPointer, true)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="lunia-fade">
      <div
        v-if="open"
        ref="menuEl"
        role="menu"
        aria-label="上下文菜单"
        class="lunia-ui-context-menu fixed z-[var(--z-context-menu)] min-w-[216px] rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--surface-panel)] p-1.5 text-[length:var(--font-size-ui)] text-[var(--text-primary)] shadow-[var(--shadow-float)]"
        :style="{ left: `${pos.left}px`, top: `${pos.top}px` }"
        @contextmenu.prevent
      >
        <template v-for="item in items" :key="item.id">
          <div v-if="item.dividerBefore" class="lunia-ui-context-divider my-1.5 h-px bg-[var(--border-subtle)]" />
          <button
            type="button"
            role="menuitem"
            :disabled="item.disabled"
            class="lunia-ui-context-item lunia-press flex w-full items-center justify-between gap-4 rounded-[var(--radius-ctrl)] px-2.5 py-1.5 text-left font-medium disabled:opacity-40"
            :class="
              item.danger
                ? 'is-danger text-[var(--status-danger)] hover:bg-[var(--status-danger-bg)]'
                : 'hover:bg-[var(--surface-recess)]'
            "
            @click="selectItem(item)"
          >
            <span>{{ item.label }}</span>
            <kbd
              v-if="item.shortcut"
              class="lunia-ui-context-kbd font-mono text-[length:var(--font-size-micro)] text-[var(--text-subtle)]"
            >
              {{ item.shortcut }}
            </kbd>
          </button>
        </template>
      </div>
    </Transition>
  </Teleport>
</template>
