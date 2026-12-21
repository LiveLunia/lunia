<script setup lang="ts">
import { LInput } from '@lunia/ui'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()

function fieldIssue(path: string) {
  return store.configValidation.issues.find((i) => i.path === path)
}
</script>

<template>
  <div v-if="store.draftConfig" class="max-w-[380px] space-y-5">
    <label class="lunia-field block space-y-2">
      <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">单次最大续接轮数</span>
      <LInput
        :model-value="store.draftConfig.harness.maxTurns"
        type="number"
        mono
        min="1"
        max="50"
        data-field-path="harness.max_turns"
        :invalid="fieldIssue('harness.max_turns')?.severity === 'error'"
        @update:model-value="(v) => (store.draftConfig!.harness.maxTurns = v === '' ? 1 : Math.trunc(Number(v)))"
      />
    </label>
  </div>
</template>
