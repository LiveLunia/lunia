<script setup lang="ts">
import { LDialog } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()

const groups = [
  {
    title: '全局导航',
    items: [
      { keys: 'Ctrl + K', label: '打开命令面板' },
      { keys: '?', label: '显示快捷键一览' },
      {
        keys: isMockMode ? 'Alt + Q / W / E / R / T' : 'Alt + Q / W / E / T',
        label: isMockMode
          ? '切换 提示词 / 配置 / 日志 / 插件 / 设置'
          : '切换 提示词 / 配置 / 日志 / 设置',
      },
      { keys: 'Esc', label: '关闭浮层或检查器' },
    ],
  },
  {
    title: '编辑与调试',
    items: [
      { keys: 'Ctrl + S', label: '保存当前文档或配置' },
      { keys: 'Ctrl + \\', label: '展开 / 收起悬浮检查器' },
      { keys: 'Ctrl + D', label: '切换修改对比视图' },
      { keys: 'Ctrl + F', label: '在编辑器中查找' },
    ],
  },
]
</script>

<template>
  <LDialog v-model:open="store.shortcutsOpen" title="键盘快捷键" width-class="max-w-2xl">
    <div class="grid grid-cols-1 gap-6 sm:grid-cols-2">
      <div v-for="group in groups" :key="group.title" class="space-y-3">
        <h3 class="text-[length:var(--font-size-ui)] font-semibold text-[var(--text-secondary)]">{{ group.title }}</h3>
        <div class="divide-y divide-[var(--border-subtle)]">
          <div
            v-for="item in group.items"
            :key="item.keys"
            class="flex items-center justify-between gap-3 py-2.5 text-[length:var(--font-size-ui)]"
          >
            <span class="text-[var(--text-primary)]">{{ item.label }}</span>
            <kbd
              class="shrink-0 rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-app)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-secondary)]"
            >
              {{ item.keys }}
            </kbd>
          </div>
        </div>
      </div>
    </div>
  </LDialog>
</template>
