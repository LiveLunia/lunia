<script setup lang="ts">
import { computed, ref } from 'vue'
import { LButton } from '@lunia/ui'
import { LInput } from '@lunia/ui'
import { LSelect } from '@lunia/ui'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()
const allowlistInput = ref('')

const chatModelMissing = computed(() => {
  const cfg = store.draftConfig
  if (!cfg || !cfg.actor.chatModel) return false
  return !cfg.llm.models.some((m) => m.alias === cfg.actor.chatModel)
})

const chatModelInvalid = computed(() =>
  store.configValidation.issues.some((i) => i.path === 'actor.chat_model' && i.severity === 'error'),
)

function addAllowlistEntry() {
  if (!store.draftConfig) return
  const val = allowlistInput.value.trim()
  if (!val) return
  if (!store.draftConfig.actor.response.privateAllowlist.includes(val)) {
    store.draftConfig.actor.response.privateAllowlist.push(val)
  }
  allowlistInput.value = ''
}

function removeAllowlistEntry(val: string) {
  if (!store.draftConfig) return
  store.draftConfig.actor.response.privateAllowlist =
    store.draftConfig.actor.response.privateAllowlist.filter((v) => v !== val)
}
</script>

<template>
  <div v-if="store.draftConfig" class="space-y-6">
    <div class="grid grid-cols-1 gap-6 sm:grid-cols-2">
      <label class="lunia-field block space-y-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">角色名称</span>
        <LInput v-model="store.draftConfig.actor.name" />
      </label>

      <label class="lunia-field block space-y-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">角色标识</span>
        <LInput v-model="store.draftConfig.actor.id" mono />
      </label>

      <label class="lunia-field block space-y-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">主对话模型</span>
        <LSelect
          v-model="store.draftConfig.actor.chatModel"
          mono
          data-field-path="actor.chat_model"
          :invalid="chatModelInvalid"
        >
          <option
            v-if="chatModelMissing"
            :value="store.draftConfig.actor.chatModel"
            disabled
          >
            {{ store.draftConfig.actor.chatModel }}（未声明）
          </option>
          <option
            v-for="(m, idx) in store.draftConfig.llm.models"
            :key="`${idx}-${m.alias}`"
            :value="m.alias"
          >
            {{ m.alias || '未命名' }} → {{ m.modelId }}
          </option>
        </LSelect>
      </label>

      <label class="lunia-field block space-y-2">
        <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">群聊唤醒词</span>
        <LInput v-model="store.draftConfig.actor.response.groupTrigger" mono />
      </label>
    </div>

    <div class="space-y-2.5 border-t border-[var(--border-subtle)] pt-6">
      <span class="lunia-heading-tactile inline-block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">
        私聊白名单
      </span>
      <div class="flex flex-wrap items-center gap-2">
        <span
          v-for="uid in store.draftConfig.actor.response.privateAllowlist"
          :key="uid"
          class="lunia-chip-tactile inline-flex items-center gap-1.5 rounded-[var(--radius-tag)] border border-[var(--border-default)] bg-[var(--surface-app)] px-2.5 py-1 font-mono text-[length:var(--font-size-ui)] text-[var(--text-primary)]"
        >
          <span>{{ uid }}</span>
          <button
            type="button"
            :aria-label="`移除 ${uid}`"
            class="text-[var(--text-subtle)] hover:text-[var(--status-danger)]"
            @click="removeAllowlistEntry(uid)"
          >
            ×
          </button>
        </span>
        <div class="inline-flex items-center gap-1.5">
          <div class="w-44">
            <LInput
              v-model="allowlistInput"
              size="md"
              mono
              placeholder="输入 QQ 号回车"
              @keydown.enter.prevent="addAllowlistEntry"
            />
          </div>
          <LButton variant="ghost" size="sm" @click="addAllowlistEntry">添加</LButton>
        </div>
      </div>
    </div>
  </div>
</template>
