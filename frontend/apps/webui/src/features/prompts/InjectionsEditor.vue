<script setup lang="ts">
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-vue-next'
import { LButton } from '@lunia/ui'
import { LIconButton } from '@lunia/ui'
import { LInput } from '@lunia/ui'
import { LSelect } from '@lunia/ui'
import { LSwitch } from '@lunia/ui'
import { estimateTokens } from '@/lib/utils'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const store = useWorkspaceStore()
</script>

<template>
  <div class="mx-auto w-full max-w-[920px] px-8 py-6">
    <div class="flex items-center justify-between border-b border-[var(--border-subtle)] pb-4">
      <h1 class="lunia-title lunia-heading-tactile text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
        动态注入序列
      </h1>
      <LButton variant="secondary" size="sm" @click="store.addInjection()">
        <Plus class="h-4 w-4" />
        <span>添加注入</span>
      </LButton>
    </div>

    <div class="divide-y divide-[var(--border-default)]">
      <div
        v-for="(item, idx) in store.injections"
        :key="item.id"
        class="py-5 transition-opacity"
        :class="item.enabled ? 'opacity-100' : 'opacity-60'"
      >
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex flex-wrap items-center gap-2.5">
            <LSwitch v-model="item.enabled" :aria-label="`启用 ${item.key}`" />
            <div class="w-48">
              <LInput v-model="item.key" size="sm" mono aria-label="注入键名" />
            </div>
            <div class="w-28">
              <LSelect v-model="item.role" size="sm" aria-label="注入角色">
                <option value="system">system</option>
                <option value="user">user</option>
                <option value="assistant">assistant</option>
              </LSelect>
            </div>
            <div class="w-28">
              <LSelect
                :model-value="String(item.position)"
                size="sm"
                mono
                aria-label="注入位置"
                @update:model-value="(v) => (item.position = v === 'start' ? 'start' : Number(v))"
              >
                <option value="start">@start</option>
                <option value="0">@tail</option>
                <option value="1">@tail-1</option>
                <option value="2">@tail-2</option>
              </LSelect>
            </div>
            <div class="w-28">
              <LSelect v-model="item.mode" size="sm" mono aria-label="合并模式">
                <option value="append">append</option>
                <option value="replace">replace</option>
              </LSelect>
            </div>
          </div>

          <div class="flex items-center gap-1">
            <span class="lunia-ink-tactile mr-2 font-mono text-[length:var(--font-size-sm)] tabular-nums text-[var(--text-muted)]">
              {{ estimateTokens(item.content).toLocaleString() }} tok
            </span>
            <LIconButton
              label="上移"
              tooltip="上移"
              size="xs"
              tone="subtle"
              :disabled="idx === 0"
              @click="store.moveInjection(idx, -1)"
            >
              <ArrowUp class="h-4 w-4" />
            </LIconButton>
            <LIconButton
              label="下移"
              tooltip="下移"
              size="xs"
              tone="subtle"
              :disabled="idx === store.injections.length - 1"
              @click="store.moveInjection(idx, 1)"
            >
              <ArrowDown class="h-4 w-4" />
            </LIconButton>
            <LIconButton
              label="删除此条注入"
              tooltip="删除此条注入"
              size="xs"
              danger
              @click="store.removeInjection(item.id)"
            >
              <Trash2 class="h-4 w-4" />
            </LIconButton>
          </div>
        </div>

        <textarea
          v-model="item.content"
          rows="2"
          aria-label="注入文本"
          class="mt-3 w-full resize-y rounded-[var(--radius-ctrl)] border border-[var(--border-default)] bg-[var(--surface-app)] px-3.5 py-2.5 text-[length:var(--font-size-body)] leading-[var(--leading-body)] text-[var(--text-primary)] focus:border-[var(--border-focus)] focus:bg-[var(--surface-panel)] focus:outline-none"
        />
      </div>
    </div>
  </div>
</template>
