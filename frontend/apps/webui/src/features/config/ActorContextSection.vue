<script setup lang="ts">
import { computed } from 'vue'
import { LHelpPopover, LInput } from '@lunia/ui'
import { COMMON_IANA_TIMEZONES, getBrowserTimezone } from '@/lib/timezone'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()

const browserTimezone = getBrowserTimezone()
const quickTimezones = computed(() => {
  const list = ['UTC', browserTimezone, 'Asia/Shanghai']
  return [...new Set(list)]
})

function fieldError(path: string): string | null {
  return store.configValidation.issues.find((i) => i.path === path && i.severity === 'error')?.message ?? null
}

function setPositiveInt(
  key: 'tokenBudget' | 'trimTurns' | 'timeGapMinutes',
  raw: string | number,
) {
  if (!store.draftConfig) return
  const num = Number(raw)
  store.draftConfig.actor.context[key] = Number.isFinite(num) ? Math.trunc(num) : 0
}
</script>

<template>
  <div v-if="store.draftConfig" class="space-y-6">
    <div class="grid grid-cols-1 gap-6 sm:grid-cols-2">
      <!-- Token Budget -->
      <div class="lunia-field space-y-2">
        <div class="inline-flex items-center gap-1">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">Token 预算</span>
          <LHelpPopover label="查看 Token 预算说明" title="上下文 Token 预算（token_budget）" side="top" align="start">
            <p>单次发给模型的上下文 Token 上限水位（默认 <code class="font-mono text-[var(--text-primary)]">16384</code>）。</p>
            <p class="text-[var(--text-muted)]">超出预算时按「每次裁剪轮数」批量移出最早的完整旧轮，并受所选模型上下文窗口约束。</p>
          </LHelpPopover>
        </div>
        <LInput
          :model-value="store.draftConfig.actor.context.tokenBudget"
          type="number"
          mono
          min="1"
          step="1024"
          placeholder="16384"
          data-field-path="actor.context.token_budget"
          :invalid="Boolean(fieldError('actor.context.token_budget'))"
          @update:model-value="(v) => setPositiveInt('tokenBudget', v)"
        />
        <p
          v-if="fieldError('actor.context.token_budget')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('actor.context.token_budget') }}
        </p>
      </div>

      <!-- Trim Turns -->
      <div class="lunia-field space-y-2">
        <div class="inline-flex items-center gap-1">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">每次裁剪轮数</span>
          <LHelpPopover label="查看每次裁剪轮数说明" title="批量裁剪旧轮（trim_turns）" side="top" align="start">
            <p>上下文触及 Token 预算时，单次成批裁剪掉的最早完整对话轮数（默认 <code class="font-mono text-[var(--text-primary)]">2</code>）。</p>
            <p class="text-[var(--text-muted)]">按完整轮次裁剪可保持前缀稳定，避免逐条微调频繁击穿缓存。</p>
          </LHelpPopover>
        </div>
        <LInput
          :model-value="store.draftConfig.actor.context.trimTurns"
          type="number"
          mono
          min="1"
          step="1"
          placeholder="2"
          data-field-path="actor.context.trim_turns"
          :invalid="Boolean(fieldError('actor.context.trim_turns'))"
          @update:model-value="(v) => setPositiveInt('trimTurns', v)"
        />
        <p
          v-if="fieldError('actor.context.trim_turns')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('actor.context.trim_turns') }}
        </p>
      </div>

      <!-- Time Gap Minutes -->
      <div class="lunia-field space-y-2">
        <div class="inline-flex items-center gap-1">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">时间展示间隔（分钟）</span>
          <LHelpPopover label="查看时间展示间隔说明" title="时间分割间隔（time_gap_minutes）" side="top" align="start">
            <p>相邻消息间隔超过该分钟数时，在角色上下文中插入时间提示头（默认 <code class="font-mono text-[var(--text-primary)]">30</code> 分钟）。</p>
          </LHelpPopover>
        </div>
        <LInput
          :model-value="store.draftConfig.actor.context.timeGapMinutes"
          type="number"
          mono
          min="1"
          step="5"
          placeholder="30"
          data-field-path="actor.context.time_gap_minutes"
          :invalid="Boolean(fieldError('actor.context.time_gap_minutes'))"
          @update:model-value="(v) => setPositiveInt('timeGapMinutes', v)"
        />
        <p
          v-if="fieldError('actor.context.time_gap_minutes')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('actor.context.time_gap_minutes') }}
        </p>
      </div>

      <!-- Actor Perception Timezone -->
      <div class="lunia-field space-y-2">
        <div class="inline-flex items-center gap-1">
          <span class="text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">角色感知时区</span>
          <LHelpPopover label="查看角色感知时区说明" title="角色感知时区（actor.context.timezone）" side="top" align="start">
            <p>决定角色在对话上下文中感知到的时间头时区（IANA 名称，默认 <code class="font-mono text-[var(--text-primary)]">UTC</code>，例如 <code class="font-mono text-[var(--text-primary)]">Asia/Shanghai</code>）。</p>
            <p class="text-[var(--text-muted)]">与「设置 → 显示与服务」中的面板日志显示时区相互独立；修改后需重启角色生效。</p>
          </LHelpPopover>
        </div>
        <LInput
          v-model="store.draftConfig.actor.context.timezone"
          mono
          list="lunia-actor-timezones"
          placeholder="UTC 或 Asia/Shanghai"
          data-field-path="actor.context.timezone"
          :invalid="Boolean(fieldError('actor.context.timezone'))"
        />
        <datalist id="lunia-actor-timezones">
          <option v-for="tz in COMMON_IANA_TIMEZONES" :key="tz" :value="tz" />
        </datalist>
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            v-for="tz in quickTimezones"
            :key="tz"
            type="button"
            class="lunia-press rounded-[var(--radius-xs)] bg-[var(--surface-app)] px-2 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-muted)] hover:bg-[var(--accent-wash)] hover:text-[var(--accent-primary)]"
            @click="store.draftConfig.actor.context.timezone = tz"
          >
            {{ tz === browserTimezone && tz !== 'UTC' ? `${tz}（本机）` : tz }}
          </button>
        </div>
        <p
          v-if="fieldError('actor.context.timezone')"
          role="alert"
          class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
        >
          {{ fieldError('actor.context.timezone') }}
        </p>
      </div>
    </div>
  </div>
</template>
