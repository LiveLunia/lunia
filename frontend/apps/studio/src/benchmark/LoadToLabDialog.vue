<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, ArrowRight, FlaskConical } from 'lucide-vue-next'
import { LDialog } from '@lunia/ui'
import {
  applyBenchmarkLoadToLab,
  computeLabLoadDiff,
  type LabLoadSource,
} from '../domain/benchmarkLabBridge'
import { labInput, notify, openWorkspace } from '../stores/studio'
import { labDirty, labMode, labSelectedVariant, variants } from '../stores/experiment'

const open = defineModel<boolean>('open', { required: true })
const props = defineProps<{
  source: LabLoadSource | null
}>()

const targetVariant = ref(0)

watch(
  open,
  (isOpen) => {
    if (!isOpen) return
    targetVariant.value = labSelectedVariant.value
  },
  { immediate: true },
)

const groupLetter = computed(() => (props.source ? 'ABCD'[props.source.groupIndex] ?? 'A' : 'A'))

const sourceTitle = computed(() => {
  if (!props.source) return ''
  if (props.source.kind === 'sample') {
    return `单样本 ${props.source.trial.id} · ${groupLetter.value} 组 (${props.source.scheme.model})`
  }
  return `整组 ${groupLetter.value} · ${props.source.scheme.model}（共 ${props.source.sampleCount} 条样本）`
})

const sourceMeta = computed(() => {
  if (!props.source) return ''
  const s = props.source.scheme
  return `${props.source.dataset} · 提示词 ${s.prompt} · T ${s.temperature} · Top P ${s.topP}`
})

const diffs = computed(() => {
  if (!props.source) return []
  return computeLabLoadDiff(variants.value[targetVariant.value], labInput.value, props.source)
})

function confirmLoad() {
  if (!props.source) return
  const target = variants.value[targetVariant.value]
  const res = applyBenchmarkLoadToLab(target, props.source)
  if (res.nextInput && res.nextInput.trim()) {
    labInput.value = res.nextInput
  }
  labSelectedVariant.value = targetVariant.value
  labMode.value = 'prompt'
  labDirty.value = true
  const slotLabel = targetVariant.value === 0 ? '方案 A' : '方案 B'
  const kindLabel = props.source.kind === 'sample' ? `样本 ${props.source.trial.id}` : `${groupLetter.value} 组实验配置`
  open.value = false
  openWorkspace('lab')
  notify(`已将「${kindLabel}」载入 Lab ${slotLabel}`)
}
</script>

<template>
  <LDialog
    v-model:open="open"
    title="载入 Lab 复现"
    :description="sourceTitle"
    width-class="max-w-xl"
  >
    <div v-if="source" class="studio-scope load-body">
      <div class="load-source-meta">
        <FlaskConical class="sm" />
        <span>{{ sourceMeta }}</span>
      </div>

      <div class="load-field">
        <span>选择载入目标方案</span>
        <div class="seg-pair">
          <button type="button" :class="{ on: targetVariant === 0 }" @click="targetVariant = 0">
            方案 A · {{ variants[0].model }}
          </button>
          <button type="button" :class="{ on: targetVariant === 1 }" @click="targetVariant = 1">
            方案 B · {{ variants[1].model }}
          </button>
        </div>
      </div>

      <div v-if="labDirty" class="load-warn">
        <AlertTriangle class="sm" />
        <span>Lab 存在未保存修改，确认载入后将覆盖目标方案的以下字段，另一方案不受影响。</span>
      </div>

      <div class="diff-box">
        <div class="diff-head">
          <span>覆盖差异确认</span>
          <small>{{ diffs.length ? `${diffs.length} 项变更` : '配置完全一致' }}</small>
        </div>

        <p v-if="!diffs.length" class="diff-empty">
          目标方案 {{ targetVariant === 0 ? 'A' : 'B' }} 与当前来源参数完全一致，确认后直接前往 Lab。
        </p>

        <div v-else class="diff-list">
          <div v-for="(d, idx) in diffs" :key="idx" class="diff-item">
            <span class="diff-field">{{ d.field }}</span>
            <div class="diff-values">
              <span class="val-before">{{ d.before }}</span>
              <ArrowRight class="sm diff-arrow" />
              <span class="val-after">{{ d.after }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <div class="studio-scope load-footer">
        <button type="button" @click="open = false">取消</button>
        <button type="button" class="primary" @click="confirmLoad">
          确认载入至方案 {{ targetVariant === 0 ? 'A' : 'B' }}
        </button>
      </div>
    </template>
  </LDialog>
</template>

<style scoped>
.load-body {
  display: grid;
  gap: 14px;
}

.load-source-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  border-radius: var(--radius-sm, 8px);
  background: var(--field);
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.5;
}

.load-field {
  display: grid;
  gap: 6px;
  font-size: 13px;
  color: var(--muted);
}

.seg-pair {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 6px;
}

.seg-pair button {
  height: 34px;
  border: 1px solid var(--line);
  background: var(--panel);
  font-size: 13px;
}

.seg-pair button.on {
  border-color: var(--focus);
  background: var(--active);
  color: var(--accent);
}

.load-warn {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 12px;
  border-radius: var(--radius-sm, 8px);
  background: color-mix(in srgb, var(--amber) 11%, transparent);
  color: var(--amber);
  font-size: 12.5px;
  line-height: 1.5;
}

.load-warn svg {
  flex: none;
  margin-top: 2px;
}

.diff-box {
  border: 1px solid var(--line);
  border-radius: var(--radius-sm, 8px);
  overflow: hidden;
}

.diff-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  border-bottom: 1px solid var(--line);
  background: var(--field);
  font-size: 12.5px;
  color: var(--muted);
}

.diff-empty {
  padding: 16px 12px;
  font-size: 13px;
  color: var(--muted);
  text-align: center;
}

.diff-list {
  display: grid;
  max-height: 220px;
  overflow-y: auto;
}

.diff-item {
  display: grid;
  gap: 4px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--line);
}

.diff-item:last-child {
  border-bottom: 0;
}

.diff-field {
  font-size: 12px;
  font-weight: 500;
  color: var(--ink);
}

.diff-values {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12.5px;
  font-family: var(--font-mono);
}

.val-before {
  color: var(--muted);
  text-decoration: line-through;
  word-break: break-word;
}

.diff-arrow {
  color: var(--muted);
  flex: none;
}

.val-after {
  color: var(--accent);
  word-break: break-word;
}

.load-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
</style>
