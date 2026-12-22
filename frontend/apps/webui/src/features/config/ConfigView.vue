<script setup lang="ts">
import { AlertCircle, Code2, Plus, RefreshCw, ShieldCheck } from 'lucide-vue-next'
import { computed } from 'vue'
import { LButton, LEmptyState, LTooltip } from '@lunia/ui'
import LDiffView from '@/components/ui/LDiffView.vue'
import { isMockMode } from '@/config/runtimeMode'
import ActorContextSection from '@/features/config/ActorContextSection.vue'
import ActorSection from '@/features/config/ActorSection.vue'
import ApplicationSection from '@/features/config/ApplicationSection.vue'
import HarnessSection from '@/features/config/HarnessSection.vue'
import LocalYamlFrame from '@/features/config/LocalYamlFrame.vue'
import ModelsSection from '@/features/config/ModelsSection.vue'
import NapCatSection from '@/features/config/NapCatSection.vue'
import ProvidersSection from '@/features/config/ProvidersSection.vue'
import { luniaService } from '@/services/luniaService'
import { useSystemStore } from '@/stores/systemStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'
import type { ConfigDomainSection, ValidationIssue } from '@/types/lunia'

const props = defineProps<{
  sectionOverride?: ConfigDomainSection
}>()

const store = useWorkspaceStore()
const system = useSystemStore()

const sectionMeta: Record<ConfigDomainSection, { title: string; yamlKey: string }> = {
  providers: { title: '服务商', yamlKey: 'llm.providers' },
  models: { title: '模型目录', yamlKey: 'llm.models' },
  actor: { title: '基本与回应', yamlKey: 'actor' },
  actor_context: { title: '上下文与时间', yamlKey: 'actor.context' },
  napcat: { title: 'QQ · NapCat 连接', yamlKey: 'napcat' },
  application: { title: '显示与服务', yamlKey: 'application' },
  harness: { title: '框架运行限制', yamlKey: 'harness' },
}

const configReady = computed(() => isMockMode || system.capabilities.config_read)
const currentSection = computed<ConfigDomainSection>(
  () => props.sectionOverride ?? store.activeConfigSection,
)
const currentMeta = computed(() => sectionMeta[currentSection.value])
const sectionErrors = computed(() =>
  store.configValidation.issues.filter(
    (i) => i.section === currentSection.value && i.severity === 'error',
  ),
)

const sectionDraftKey = computed(() => `sec:${currentSection.value}`)
const sectionYamlState = computed(() => store.getLocalYamlDraft(sectionDraftKey.value))

function sectionYamlText(): string {
  if (!store.draftConfig) return ''
  const draft = sectionYamlState.value
  if (draft.error) return draft.text
  return luniaService.sectionToYaml(store.draftConfig, currentSection.value)
}

function toggleSectionYaml() {
  if (!store.draftConfig) return
  store.openLocalYaml(
    sectionDraftKey.value,
    luniaService.sectionToYaml(store.draftConfig, currentSection.value),
  )
}

function onSectionYamlEdit(val: string) {
  store.updateLocalYaml(sectionDraftKey.value, val, (s) =>
    store.applySectionYaml(currentSection.value, s),
  )
}

function revertSectionYaml() {
  if (!store.draftConfig) return
  store.revertLocalYaml(
    sectionDraftKey.value,
    luniaService.sectionToYaml(store.draftConfig, currentSection.value),
  )
}

function addProvider() {
  if (!store.draftConfig) return
  const existingIds = new Set(store.draftConfig.llm.providers.map((p) => p.id))
  let idx = store.draftConfig.llm.providers.length + 1
  while (existingIds.has(`custom_${idx}`)) idx += 1
  const id = `custom_${idx}`
  store.draftConfig.llm.providers.push({
    id,
    name: isMockMode ? `自定义节点 ${idx}` : id,
    providerType: 'openai_compatible',
    enabled: true,
    baseUrl: 'https://api.example.com/v1',
    keySource: 'local',
    secretSource: 'none',
    apiKeyEnv: isMockMode ? `CUSTOM_${idx}_API_KEY` : '',
    apiKeyConfigured: false,
    apiKeyMasked: '未配置',
    status: 'untested',
  })
}

function addModel() {
  store.addModelForProvider()
}

function focusField(issue: ValidationIssue) {
  if (issue.section !== 'yaml') {
    store.activeConfigSection = issue.section
  }
  store.configDiffOpen = false
  window.setTimeout(() => {
    const el = document.querySelector<HTMLElement>(`[data-field-path="${issue.path}"]`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      el.focus()
    }
  }, 60)
}

defineExpose({ focusField })
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--surface-panel)]">
    <div
      v-if="store.revisionConflict && !isMockMode"
      role="alert"
      class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-8 py-2.5 text-[length:var(--font-size-sm)] text-[var(--status-warning)]"
    >
      <div class="flex items-center gap-2">
        <AlertCircle class="h-4 w-4 shrink-0" />
        <span>{{ store.revisionConflictMessage || '配置已在外部更新，存在修订冲突，请重新加载最新配置。' }}</span>
      </div>
      <LButton variant="secondary" size="sm" :loading="store.loadingConfig" @click="store.reloadFromBackend()">
        <RefreshCw v-if="!store.loadingConfig" class="h-3.5 w-3.5" />
        <span>重新加载</span>
      </LButton>
    </div>

    <div v-if="!configReady" class="flex min-h-0 flex-1 items-center justify-center px-8">
      <LEmptyState
        title="配置接口尚未开放"
        detail="等待后端开放配置读取与保存能力，正式模式不展示模拟配置。"
      >
        <template #action>
          <LButton variant="secondary" size="sm" :loading="system.checking" @click="system.probe()">
            <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" />
            <span>重新探测能力</span>
          </LButton>
        </template>
      </LEmptyState>
    </div>

    <div
      v-else-if="!store.draftConfig && store.configLoadError"
      class="flex min-h-0 flex-1 items-center justify-center px-8"
    >
      <LEmptyState title="无法读取配置" :detail="store.configLoadError">
        <template #action>
          <LButton variant="secondary" size="sm" :loading="store.loadingConfig" @click="store.reloadFromBackend()">
            <RefreshCw v-if="!store.loadingConfig" class="h-3.5 w-3.5" />
            <span>重试加载</span>
          </LButton>
        </template>
      </LEmptyState>
    </div>

    <div v-else-if="!store.draftConfig" class="flex min-h-0 flex-1 items-center justify-center px-8">
      <LEmptyState title="正在读取配置…" />
    </div>

    <div v-else-if="store.configDiffOpen" class="flex min-h-0 flex-1 flex-col">
      <div class="flex shrink-0 items-center justify-between border-b border-[var(--border-subtle)] px-8 py-5">
        <div class="flex items-baseline gap-3">
          <h1 class="lunia-title lunia-heading-tactile text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
            变更对比
          </h1>
          <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
            {{ store.configRevision.slice(0, 12) }}
          </span>
        </div>
        <LButton variant="ghost" size="sm" @click="store.configDiffOpen = false">返回表单</LButton>
      </div>

      <div
        v-if="store.hasPendingSecretMutations"
        class="flex shrink-0 items-center gap-2 border-b border-[var(--border-subtle)] bg-[var(--surface-app)] px-8 py-2.5 text-[length:var(--font-size-sm)] text-[var(--text-secondary)]"
      >
        <ShieldCheck class="h-4 w-4 shrink-0 text-[var(--accent-primary)]" />
        <span>待提交的密钥替换/清除操作已独立隔离，不会出现在 YAML 与差异对比中。</span>
      </div>

      <div class="min-h-0 flex-1 overflow-auto">
        <LDiffView :before="store.savedYaml" :after="store.liveDraftYaml" label="已保存 → 当前草稿" />
      </div>
    </div>

    <template v-else>
      <div class="flex shrink-0 flex-wrap items-center justify-between gap-4 border-b border-[var(--border-subtle)] px-8 py-5">
        <div class="flex items-baseline gap-3">
          <h1 class="lunia-title lunia-heading-tactile text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
            {{ currentMeta.title }}
          </h1>
          <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
            {{ currentMeta.yamlKey }}
          </span>
        </div>

        <div class="flex items-center gap-1.5">
          <LButton
            v-if="currentSection === 'providers' && !sectionYamlState.open"
            variant="ghost"
            size="sm"
            @click="addProvider"
          >
            <Plus class="h-4 w-4" />
            <span>新增服务商</span>
          </LButton>

          <LButton
            v-if="currentSection === 'models' && !sectionYamlState.open"
            variant="ghost"
            size="sm"
            @click="addModel"
          >
            <Plus class="h-4 w-4" />
            <span>新增模型</span>
          </LButton>

          <LTooltip :text="sectionYamlState.open ? '返回表单' : '编辑分组 YAML'">
            <button
              type="button"
              :aria-label="sectionYamlState.open ? '返回可视化表单' : `编辑 ${currentMeta.title} YAML`"
              :aria-pressed="sectionYamlState.open"
              class="lunia-press inline-flex h-[var(--ctrl-sm)] items-center gap-1.5 rounded-[var(--radius-ctrl)] px-2.5 text-[length:var(--font-size-sm)] font-medium"
              :class="
                sectionYamlState.open
                  ? 'bg-[var(--accent-wash)] text-[var(--accent-primary)]'
                  : 'text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]'
              "
              @click="toggleSectionYaml"
            >
              <Code2 class="h-4 w-4" :stroke-width="1.8" />
              <span>{{ sectionYamlState.open ? '返回表单' : 'YAML' }}</span>
            </button>
          </LTooltip>
        </div>
      </div>

      <div
        v-if="sectionErrors.length > 0 && !sectionYamlState.open"
        class="shrink-0 border-b border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-8 py-2.5 text-[length:var(--font-size-ui)]"
      >
        <div class="flex flex-wrap items-center gap-x-4 gap-y-1">
          <button
            v-for="issue in sectionErrors"
            :key="`${issue.path}-${issue.message}`"
            type="button"
            class="inline-flex items-center gap-1.5 text-left text-[var(--status-danger)] hover:underline"
            @click="focusField(issue)"
          >
            <AlertCircle class="h-4 w-4 shrink-0" />
            <span>{{ issue.message }}</span>
          </button>
        </div>
      </div>

      <div class="min-h-0 flex-1 overflow-auto px-8 py-6">
        <Transition name="lunia-swap" mode="out-in">
          <LocalYamlFrame
            v-if="sectionYamlState.open"
            :key="`yaml-${currentSection}`"
            class="h-full"
            :model-value="sectionYamlText()"
            :yaml-path="currentMeta.yamlKey"
            :error="sectionYamlState.error"
            @update:model-value="onSectionYamlEdit"
            @revert="revertSectionYaml"
          />

          <ProvidersSection v-else-if="currentSection === 'providers'" key="form-providers" />
          <ModelsSection v-else-if="currentSection === 'models'" key="form-models" />
          <ActorSection v-else-if="currentSection === 'actor'" key="form-actor" />
          <ActorContextSection v-else-if="currentSection === 'actor_context'" key="form-actor-context" />
          <NapCatSection v-else-if="currentSection === 'napcat'" key="form-napcat" />
          <ApplicationSection v-else-if="currentSection === 'application'" key="form-application" />
          <HarnessSection v-else key="form-harness" />
        </Transition>
      </div>
    </template>
  </div>
</template>
