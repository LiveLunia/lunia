<script setup lang="ts">
import { LHelpPopover, LInput } from '@lunia/ui'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()

function fieldError(path: string): string | null {
  return store.configValidation.issues.find((i) => i.path === path && i.severity === 'error')?.message ?? null
}
</script>

<template>
  <div v-if="store.draftConfig" class="max-w-[420px] space-y-5">
    <div class="lunia-field space-y-2">
      <div class="inline-flex items-center gap-1">
        <label
          for="harness-max-turns"
          class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]"
        >
          框架对话轮次上限
        </label>
        <LHelpPopover label="查看运行限制说明" title="框架级运行限制（harness.max_turns）" side="top" align="start">
          <p>控制框架对话服务与上下文窗口保留的最大轮次数，当前归属配置文件中的 <code class="font-mono text-[var(--text-primary)]">harness.max_turns</code>。</p>
          <p class="text-[var(--text-muted)]">如后续后端拆分角色级上下文限制，该项归属将随正式契约同步调整。</p>
        </LHelpPopover>
      </div>
      <LInput
        id="harness-max-turns"
        :model-value="store.draftConfig.harness.maxTurns"
        type="number"
        mono
        min="1"
        max="50"
        data-field-path="harness.max_turns"
        :invalid="Boolean(fieldError('harness.max_turns'))"
        @update:model-value="(v) => (store.draftConfig!.harness.maxTurns = v === '' ? 0 : Math.trunc(Number(v)))"
      />
      <p
        v-if="fieldError('harness.max_turns')"
        role="alert"
        class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
      >
        {{ fieldError('harness.max_turns') }}
      </p>
    </div>
  </div>
</template>
