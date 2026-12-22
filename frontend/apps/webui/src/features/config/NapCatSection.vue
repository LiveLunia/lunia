<script setup lang="ts">
import { ChevronDown, Eye, EyeOff } from 'lucide-vue-next'
import { computed, ref, watch } from 'vue'
import { LButton, LInput } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()
const replacingToken = ref(false)
const showToken = ref(false)
const advancedOpen = ref(false)

watch(
  () => [store.configRevision, store.hasPendingSecretMutations] as const,
  ([, pending]) => {
    if (!pending) {
      replacingToken.value = false
      showToken.value = false
    }
  },
)

const SECRET_KEY = 'napcat:token'

const tokenMutation = computed(() => store.getSecretMutation(SECRET_KEY))
const tokenInputValue = computed(() =>
  tokenMutation.value.action === 'replace' ? tokenMutation.value.value : '',
)

function fieldIssue(path: string) {
  return store.configValidation.issues.find((i) => i.path === path)
}

function secretSourceLabel(source?: 'local' | 'environment' | 'none') {
  if (source === 'local') return '本地密钥'
  if (source === 'environment') return '环境变量'
  return '未配置'
}

function startReplace() {
  store.resetSecretMutation(SECRET_KEY)
  replacingToken.value = true
}

function cancelReplace() {
  store.resetSecretMutation(SECRET_KEY)
  replacingToken.value = false
  showToken.value = false
}

function markClear() {
  replacingToken.value = false
  showToken.value = false
  store.setSecretClear(SECRET_KEY)
}

function undoClear() {
  store.resetSecretMutation(SECRET_KEY)
}
</script>

<template>
  <div v-if="store.draftConfig" class="space-y-5">
    <div class="grid grid-cols-1 gap-6 sm:grid-cols-2">
      <label class="lunia-field block space-y-2 sm:col-span-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">WebSocket 地址</span>
        <LInput
          v-model="store.draftConfig.napcat.url"
          mono
          placeholder="ws://127.0.0.1:3001"
          data-field-path="napcat.url"
          :invalid="fieldIssue('napcat.url')?.severity === 'error'"
        />
      </label>

      <label class="lunia-field block space-y-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">适配器标识</span>
        <LInput v-model="store.draftConfig.napcat.adapterId" mono />
      </label>

      <!-- Default Direct NapCat Token UX (ephemeral memory-only mutation) -->
      <div class="lunia-field space-y-2">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">NapCat Token</span>
          <span
            class="font-mono text-[length:var(--font-size-micro)]"
            :class="store.draftConfig.napcat.tokenConfigured ? 'text-[var(--text-muted)]' : 'text-[var(--status-warning)]'"
          >
            {{ secretSourceLabel(store.draftConfig.napcat.secretSource) }}
          </span>
        </div>

        <div
          v-if="tokenMutation.action === 'clear'"
          class="flex h-[var(--ctrl-lg)] items-center justify-between gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
        >
          <span class="truncate">保存后将清除本地 Token</span>
          <button type="button" class="shrink-0 font-medium underline hover:opacity-80" @click="undoClear">
            撤销
          </button>
        </div>

        <div
          v-else-if="store.draftConfig.napcat.tokenConfigured && !replacingToken"
          class="flex h-[var(--ctrl-lg)] items-center justify-between gap-2 rounded-[var(--radius-ctrl)] border border-[var(--border-default)] bg-[var(--surface-app)] px-3"
        >
          <span class="truncate font-mono text-[length:var(--font-size-code)] text-[var(--text-primary)]">
            {{ store.draftConfig.napcat.tokenMasked }}
          </span>
          <div class="flex shrink-0 items-center gap-1">
            <button
              type="button"
              class="lunia-press rounded-[var(--radius-xs)] px-2 py-1 text-[length:var(--font-size-sm)] font-medium text-[var(--accent-primary)] hover:bg-[var(--accent-wash)]"
              @click="startReplace"
            >
              替换
            </button>
            <button
              v-if="store.draftConfig.napcat.secretSource === 'local' || isMockMode"
              type="button"
              class="lunia-press rounded-[var(--radius-xs)] px-2 py-1 text-[length:var(--font-size-sm)] font-medium text-[var(--status-danger)] hover:bg-[var(--status-danger-bg)]"
              @click="markClear"
            >
              清除
            </button>
          </div>
        </div>

        <div v-else class="flex items-center gap-1.5">
          <div class="relative min-w-0 flex-1">
            <LInput
              :model-value="tokenInputValue"
              :type="showToken ? 'text' : 'password'"
              mono
              autocomplete="off"
              placeholder="输入 NapCat Token（保存后自动清空）"
              class="!pr-10"
              @update:model-value="(val) => store.setSecretReplace(SECRET_KEY, String(val))"
            />
            <button
              type="button"
              :aria-label="showToken ? '隐藏 Token' : '显示 Token'"
              class="lunia-press absolute top-1/2 right-1.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
              @click="showToken = !showToken"
            >
              <EyeOff v-if="showToken" class="h-4 w-4" :stroke-width="1.8" />
              <Eye v-else class="h-4 w-4" :stroke-width="1.8" />
            </button>
          </div>
          <LButton v-if="store.draftConfig.napcat.tokenConfigured" variant="ghost" size="sm" @click="cancelReplace">
            取消
          </LButton>
        </div>
      </div>
    </div>

    <!-- Advanced Settings: Environment Variable Mode tucked away cleanly -->
    <div class="border-t border-[var(--border-subtle)] pt-4">
      <button
        type="button"
        :aria-expanded="advancedOpen"
        class="inline-flex items-center gap-1 text-[length:var(--font-size-sm)] text-[var(--text-muted)] transition-colors hover:text-[var(--text-primary)]"
        @click="advancedOpen = !advancedOpen"
      >
        <ChevronDown
          class="h-3.5 w-3.5 transition-transform duration-150"
          :class="advancedOpen ? 'rotate-180' : ''"
        />
        <span>高级设置（环境变量模式）</span>
      </button>

      <div
        v-if="advancedOpen"
        class="mt-2.5 rounded-[var(--radius-ctrl)] border border-[var(--border-subtle)] bg-[var(--surface-app)] px-3.5 py-3 text-[length:var(--font-size-sm)] text-[var(--text-secondary)]"
      >
        <template v-if="isMockMode">
          <label class="lunia-field block max-w-sm space-y-1.5">
            <span class="block text-[var(--text-secondary)]">鉴权环境变量（token_env）</span>
            <LInput v-model="store.draftConfig.napcat.tokenEnv" size="md" mono placeholder="NAPCAT_TOKEN" />
          </label>
        </template>
        <template v-else>
          <p class="leading-[var(--leading-body)]">
            当前密钥来源：<span class="font-mono text-[var(--text-primary)]">{{ secretSourceLabel(store.draftConfig.napcat.secretSource) }}</span>。
            外部环境变量引用（<code class="font-mono text-[var(--text-primary)]">token_env</code>）仅在磁盘
            <code class="font-mono text-[var(--text-primary)]">config.yaml</code> 中维护；修改 WebSocket 地址或适配器标识将自动解绑旧环境变量引用。
          </p>
        </template>
      </div>
    </div>
  </div>
</template>
