<script setup lang="ts">
import { Search } from 'lucide-vue-next'
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  focusLevel,
  graphId,
  graphNames,
  openKeys,
  resetStudioLayout,
  studioLayout,
} from '@lunia/studio/shell'
import { isMockMode } from '@/config/runtimeMode'
import { useAuthStore } from '@/stores/authStore'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useToastStore } from '@/stores/toastStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { WorkspaceSection } from '@/types/lunia'

interface CommandAction {
  id: string
  group: string
  title: string
  subtitle?: string
  shortcut?: string
  run: () => void
}

const store = useWorkspaceStore()
const auth = useAuthStore()
const runtime = useRuntimeStore()
const toast = useToastStore()
const route = useRoute()
const router = useRouter()

const query = ref('')
const activeIdx = ref(0)
const inputEl = ref<HTMLInputElement | null>(null)

const currentSection = computed<WorkspaceSection>(() => {
  const s = route.meta.section as WorkspaceSection | undefined
  return s ?? 'actor'
})

function resetCurrentLayout() {
  const sec = currentSection.value
  if (sec === 'studio-graph') {
    resetStudioLayout('graph')
    toast.push({ title: '已恢复节点编辑器默认布局', tone: 'neutral' })
  } else if (sec === 'studio-lab') {
    resetStudioLayout('lab')
    toast.push({ title: '已恢复 Lab 默认布局', tone: 'neutral' })
  } else if (sec === 'studio-benchmark') {
    resetStudioLayout('benchmark')
    toast.push({ title: '已恢复 Benchmark 默认布局', tone: 'neutral' })
  } else {
    resetStudioLayout('all')
    toast.push({ title: '已恢复全部 Studio 默认布局', tone: 'neutral' })
  }
}

const actions = computed<CommandAction[]>(() => {
  const list: CommandAction[] = [
    {
      id: 'nav-actor',
      group: '工作区',
      title: '角色工作区',
      subtitle: '基本信息、模型选择、回应规则与提示词',
      shortcut: 'Alt+Q',
      run: () => void router.push('/actor'),
    },
    {
      id: 'nav-models',
      group: '工作区',
      title: '模型服务',
      subtitle: '服务商与模型目录',
      shortcut: 'Alt+W',
      run: () => void router.push('/models'),
    },
    {
      id: 'nav-platforms',
      group: '工作区',
      title: '平台接入',
      subtitle: '连接配置与平台状态',
      shortcut: 'Alt+E',
      run: () => void router.push('/platforms'),
    },
    {
      id: 'nav-runtime',
      group: '工作区',
      title: '运行日志',
      shortcut: 'Alt+R',
      run: () => void router.push('/runtime'),
    },
    {
      id: 'nav-settings',
      group: '工作区',
      title: '设置',
      subtitle: '安全认证、面板显示时区与服务状态',
      shortcut: 'Alt+T',
      run: () => void router.push('/settings'),
    },
  ]

  if (isMockMode) {
    list.push(
      {
        id: 'nav-plugins',
        group: '工作区',
        title: '插件与扩展管理',
        run: () => void router.push('/plugins'),
      },
      {
        id: 'nav-studio-graph',
        group: 'Studio',
        title: 'Studio · 节点编辑器',
        subtitle: '可视编排画布与工作流调试',
        run: () => void router.push('/studio/graph'),
      },
      {
        id: 'nav-studio-lab',
        group: 'Studio',
        title: 'Studio · Lab 实验台',
        subtitle: '提示词实验、A/B 盲测、角色观察与能力沙盒',
        run: () => void router.push('/studio/lab'),
      },
      {
        id: 'nav-studio-benchmark',
        group: 'Studio',
        title: 'Studio · Benchmark 评测',
        subtitle: '批量评测分析与运行记录检查',
        run: () => void router.push('/studio/benchmark'),
      },
      ...graphNames.map((name, idx) => ({
        id: `studio-graph-${idx}`,
        group: 'Studio 工作流',
        title: `打开工作流 · ${name}`,
        subtitle: idx === graphId.value ? '当前工作流' : '切换至节点编辑器',
        run: () => {
          graphId.value = idx
          void router.push('/studio/graph')
        },
      })),
      {
        id: 'studio-reset-layout',
        group: 'Studio 布局与视图',
        title: '恢复当前工作区默认布局',
        subtitle: '仅还原面板开合与宽度，不清空未保存草稿',
        run: resetCurrentLayout,
      },
      {
        id: 'studio-toggle-inspector',
        group: 'Studio 布局与视图',
        title: studioLayout.graphInspectorOpen ? '收起画布属性检查器' : '展开画布属性检查器',
        shortcut: 'I',
        run: () => {
          studioLayout.graphInspectorOpen = !studioLayout.graphInspectorOpen
          if (currentSection.value !== 'studio-graph') void router.push('/studio/graph')
        },
      },
      {
        id: 'studio-toggle-left-tuck',
        group: 'Studio 布局与视图',
        title: studioLayout.leftTucked ? '展开画布左导航 (D1)' : '收折画布左导航为竖条 (D2)',
        run: () => {
          studioLayout.leftTucked = !studioLayout.leftTucked
          if (currentSection.value !== 'studio-graph') void router.push('/studio/graph')
        },
      },
      {
        id: 'studio-pure-canvas',
        group: 'Studio 布局与视图',
        title: focusLevel.value === 2 ? '退出纯画布沉浸专注模式' : '进入纯画布沉浸专注模式',
        shortcut: 'Ctrl+Shift+\\',
        run: () => {
          if (currentSection.value !== 'studio-graph') void router.push('/studio/graph')
          focusLevel.value = focusLevel.value === 2 ? 0 : 2
        },
      },
      {
        id: 'studio-keys-dialog',
        group: 'Studio 布局与视图',
        title: '查看 Studio 快捷键设置',
        shortcut: 'F1',
        run: () => {
          if (!currentSection.value.startsWith('studio-')) void router.push('/studio/graph')
          openKeys.value = true
        },
      },
    )
  }

  for (const doc of store.prompts) {
    list.push({
      id: `prompt-${doc.id}`,
      group: '角色 · 提示词',
      title: `编辑 ${doc.shortLabel} · ${doc.title}`,
      subtitle: doc.filePath,
      run: () => {
        store.selectPromptModule(doc.id)
        void router.push('/actor')
      },
    })
  }

  if (isMockMode) {
    list.push({
      id: 'prompt-injections',
      group: '角色 · 提示词',
      title: '管理动态注入序列 (Injections)',
      run: () => {
        store.selectPromptModule('injections')
        void router.push('/actor')
      },
    })
  }

  list.push(
    {
      id: 'cfg-actor',
      group: '角色',
      title: '角色：基本与回应 (actor)',
      run: () => {
        store.selectActorProfile()
        void router.push('/actor')
      },
    },
    {
      id: 'cfg-actor-context',
      group: '角色',
      title: '角色：上下文与时间 (actor.context)',
      run: () => {
        store.selectActorContext()
        void router.push('/actor')
      },
    },
    {
      id: 'cfg-providers',
      group: '模型服务',
      title: '模型服务：服务商 (llm.providers)',
      run: () => {
        store.selectModelsTab('providers')
        void router.push('/models')
      },
    },
    {
      id: 'cfg-models',
      group: '模型服务',
      title: '模型服务：模型目录 (llm.models)',
      run: () => {
        store.selectModelsTab('models')
        void router.push('/models')
      },
    },
    {
      id: 'cfg-napcat',
      group: '平台接入',
      title: '平台接入：QQ · NapCat',
      run: () => {
        store.selectPlatformTab('napcat')
        void router.push('/platforms')
      },
    },
    {
      id: 'cfg-application',
      group: '设置',
      title: '设置：显示与服务 (application)',
      run: () => {
        store.selectSettingsTab('application')
        void router.push('/settings')
      },
    },
    {
      id: 'cfg-diff',
      group: '配置变更',
      title: '查看 config.yaml 变更对比',
      shortcut: 'Ctrl+D',
      run: () => {
        store.selectModelsTab('providers')
        store.configDiffOpen = true
        void router.push('/models')
      },
    },
  )

  if (isMockMode) {
    list.push({
      id: 'sim-turn',
      group: '运行时操作',
      title: '模拟一轮完整对话与媒体感知',
      run: () => store.triggerSimulatedTurn(),
    })
  }

  if (runtime.canControl) {
    list.push({
      id: 'rt-toggle',
      group: '运行时操作',
      title:
        runtime.status === 'running'
          ? '停止角色进程'
          : runtime.status === 'stopping'
            ? '强制终止角色进程'
            : '启动角色进程',
      run: () =>
        void runtime.control(
          runtime.status === 'running'
            ? 'stop'
            : runtime.status === 'stopping'
              ? 'abort'
              : 'start',
        ),
    })
  }

  list.push({
    id: 'auth-login',
    group: '会话',
    title: auth.isAuthenticated ? '退出登录' : '前往登录页',
    run: async () => {
      if (auth.isAuthenticated) {
        await auth.logout()
        runtime.reset()
        store.resetSessionState()
      }
      void router.push('/login')
    },
  })

  return list
})

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return actions.value
  return actions.value.filter(
    (a) =>
      a.title.toLowerCase().includes(q) ||
      (a.subtitle?.toLowerCase().includes(q) ?? false) ||
      a.group.toLowerCase().includes(q),
  )
})

watch(
  () => store.commandOpen,
  async (open) => {
    if (open) {
      query.value = ''
      activeIdx.value = 0
      await nextTick()
      inputEl.value?.focus()
    }
  },
)

watch(filtered, () => {
  activeIdx.value = 0
})

function close() {
  store.commandOpen = false
}

function runAction(action: CommandAction) {
  close()
  action.run()
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    e.preventDefault()
    close()
  } else if (e.key === 'ArrowDown') {
    e.preventDefault()
    activeIdx.value = filtered.value.length ? (activeIdx.value + 1) % filtered.value.length : 0
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    activeIdx.value = filtered.value.length
      ? (activeIdx.value - 1 + filtered.value.length) % filtered.value.length
      : 0
  } else if (e.key === 'Enter') {
    e.preventDefault()
    const item = filtered.value[activeIdx.value]
    if (item) runAction(item)
  }
}
</script>

<template>
  <Teleport to="body">
    <!-- Zero entrance animation (Raycast speed principle for high-frequency keyboard action) -->
    <div
      v-if="store.commandOpen"
      class="fixed inset-0 z-[var(--z-palette)] flex items-start justify-center bg-[var(--scrim)] px-4 pt-[13vh] backdrop-blur-[2px]"
      @pointerdown.self="close"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="命令面板"
        class="w-full max-w-[600px] overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--surface-panel)] shadow-[var(--shadow-modal)]"
        @keydown="onKeydown"
      >
        <div class="flex items-center gap-3 border-b border-[var(--border-default)] px-4 py-3.5">
          <Search class="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
          <input
            ref="inputEl"
            v-model="query"
            type="text"
            :placeholder="isMockMode ? '搜索提示词、配置项、插件、Studio 或运行命令…' : '搜索提示词、配置项、设置或运行命令…'"
            class="w-full bg-transparent text-[length:var(--font-size-body)] text-[var(--text-primary)] placeholder:text-[var(--text-subtle)] focus:outline-none"
          />
          <kbd
            class="rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-app)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
          >
            Esc
          </kbd>
        </div>

        <div class="max-h-[420px] overflow-auto py-1.5">
          <div v-if="filtered.length === 0" class="px-4 py-8 text-center text-[length:var(--font-size-ui)] text-[var(--text-muted)]">
            未找到匹配命令
          </div>

          <button
            v-for="(item, idx) in filtered"
            :key="item.id"
            type="button"
            class="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left"
            :class="
              idx === activeIdx
                ? 'bg-[var(--accent-wash)] text-[var(--text-primary)]'
                : 'text-[var(--text-secondary)] hover:bg-[var(--surface-app)]'
            "
            @mouseenter="activeIdx = idx"
            @click="runAction(item)"
          >
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span class="text-[length:var(--font-size-micro)] text-[var(--text-subtle)]">{{ item.group }}</span>
                <span class="truncate text-[length:var(--font-size-nav-2)] font-medium text-[var(--text-primary)]">{{ item.title }}</span>
              </div>
              <div v-if="item.subtitle" class="mt-0.5 truncate font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]">
                {{ item.subtitle }}
              </div>
            </div>
            <kbd
              v-if="item.shortcut"
              class="shrink-0 rounded-[var(--radius-xs)] border border-[var(--border-default)] bg-[var(--surface-panel)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)]"
            >
              {{ item.shortcut }}
            </kbd>
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
