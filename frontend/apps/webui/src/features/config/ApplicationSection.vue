<script setup lang="ts">
import { RefreshCw } from 'lucide-vue-next'
import { computed } from 'vue'
import { LButton, LHelpPopover, LInput, LStatusBadge } from '@lunia/ui'
import { COMMON_IANA_TIMEZONES, getBrowserTimezone } from '@/lib/timezone'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()
const system = useSystemStore()
const runtime = useRuntimeStore()

const browserTimezone = getBrowserTimezone()
const quickTimezones = computed(() => {
  const list = ['UTC', browserTimezone, 'Asia/Shanghai']
  return [...new Set(list)]
})

function fieldError(path: string): string | null {
  return store.configValidation.issues.find((i) => i.path === path && i.severity === 'error')?.message ?? null
}

const capabilityRows = computed(() => [
  { key: 'auth', label: '管理认证与会话', ready: system.capabilities.auth },
  { key: 'runtime_status', label: '角色运行状态', ready: system.capabilities.runtime_status },
  { key: 'runtime_control', label: '角色启停与重启控制', ready: system.capabilities.runtime_control },
  { key: 'config_read', label: '配置读取与校验', ready: system.capabilities.config_read },
  { key: 'config_write', label: '配置原子保存', ready: system.capabilities.config_write },
  { key: 'secrets', label: '本机密钥管理', ready: system.capabilities.secrets },
  { key: 'provider_test', label: '服务商连通探测', ready: system.capabilities.provider_test },
  { key: 'prompts', label: '四文件提示词读写', ready: system.capabilities.prompts },
  { key: 'logs', label: '实时运行日志流', ready: system.capabilities.logs },
  { key: 'turn_trace', label: '调用轮次追踪', ready: system.capabilities.turn_trace },
])

async function probeManagement() {
  const ok = await system.probe()
  if (ok) {
    await Promise.all([store.reloadFromBackend(), runtime.refresh()])
  }
}
</script>

<template>
  <div v-if="store.draftConfig" class="max-w-[640px] space-y-8">
    <!-- Application Display Timezone (Editable) -->
    <section class="space-y-3">
      <div class="inline-flex items-center gap-1.5">
        <h2 class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
          面板显示时区
        </h2>
        <LHelpPopover label="查看面板显示时区说明" title="面板显示时区（application.display_timezone）" side="bottom" align="start">
          <p>控制运行日志与轮次检查器中的时间显示格式（IANA 名称，默认 <code class="font-mono text-[var(--text-primary)]">UTC</code>）。</p>
          <p class="text-[var(--text-muted)]">与「角色 → 上下文」中的角色感知时区相互独立；保存后立即用于面板显示，不影响后端存储的 UTC 原始时间。</p>
        </LHelpPopover>
      </div>

      <div class="max-w-md space-y-2">
        <LInput
          v-model="store.draftConfig.application.displayTimezone"
          mono
          list="lunia-display-timezones"
          placeholder="UTC 或 Asia/Shanghai"
          data-field-path="application.display_timezone"
          :invalid="Boolean(fieldError('application.display_timezone'))"
        />
        <datalist id="lunia-display-timezones">
          <option v-for="tz in COMMON_IANA_TIMEZONES" :key="tz" :value="tz" />
        </datalist>

        <div class="flex flex-wrap items-center gap-1.5">
          <button
            v-for="tz in quickTimezones"
            :key="tz"
            type="button"
            class="lunia-press rounded-[var(--radius-xs)] bg-[var(--surface-app)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)] hover:bg-[var(--accent-wash)] hover:text-[var(--accent-primary)]"
            @click="store.draftConfig.application.displayTimezone = tz"
          >
            {{ tz === browserTimezone && tz !== 'UTC' ? `${tz}（本机）` : tz }}
          </button>
        </div>

        <p
          v-if="fieldError('application.display_timezone')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('application.display_timezone') }}
        </p>
      </div>
    </section>

    <!-- Management Service Status & Capabilities (Read-only) -->
    <section class="border-t border-[var(--border-subtle)] pt-6">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-1.5">
          <h2 class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
            管理服务与接口能力
          </h2>
          <LHelpPopover label="查看管理服务说明" title="Application 管理服务" side="bottom" align="start">
            <p>监听端口与工作空间路径由 CLI 参数（<code class="font-mono text-[var(--text-primary)]">--home</code>、<code class="font-mono text-[var(--text-primary)]">--port</code>）及本机 <code class="font-mono text-[var(--text-primary)]">data/web/server.toml</code> 控制。</p>
          </LHelpPopover>
        </div>

        <LButton variant="secondary" size="sm" :loading="system.checking" @click="probeManagement">
          <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" :stroke-width="1.8" />
          <span>重新探测</span>
        </LButton>
      </div>

      <p class="mt-1.5 text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
        <span v-if="system.managementStatus === 'connected'">
          已连接管理服务<span v-if="system.lastCheckedAt"> · 最近探测 {{ system.lastCheckedAt }}</span>
        </span>
        <span v-else-if="system.managementStatus === 'checking'">正在探测管理服务…</span>
        <span v-else class="text-[var(--status-danger)]">
          {{ system.managementError || '管理服务离线' }}
        </span>
      </p>

      <div class="mt-4 divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)]">
        <div
          v-for="item in capabilityRows"
          :key="item.key"
          class="flex items-center justify-between gap-3 py-2.5 text-[length:var(--font-size-ui)]"
        >
          <span class="text-[var(--text-secondary)]">{{ item.label }}</span>
          <LStatusBadge :tone="item.ready ? 'accent' : 'neutral'" size="xs">
            {{ item.ready ? '已就绪' : '待开放' }}
          </LStatusBadge>
        </div>
      </div>
    </section>
  </div>
</template>
