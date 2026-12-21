<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  FlaskConical,
  Eye,
  EyeOff,
  Play,
  GripVertical,
  Plus,
  Layers3,
  SlidersHorizontal,
  Trash2,
  Copy,
  ChevronRight,
  ScanText,
  ArrowRight,
  Workflow,
  Braces,
  Save,
  GitCompareArrows,
  ScanFace,
  Boxes,
  X,
} from 'lucide-vue-next'
import { LPopover } from '@lunia/ui'
import {
  clone,
  graphId,
  graphNames,
  labInput,
  models,
  notify,
  openWorkspace,
  stash,
  studioEmbedded,
  workspace,
} from '../stores/studio'
import { studioLayout } from '../stores/layout'
import {
  experimentGraph,
  experimentSourceNodeId,
  labDirty,
  labMode,
  labRawPreview,
  labSelectedVariant,
  variants,
} from '../stores/experiment'
import { useWorkspaceLifecycle } from '../composables/useLifecycle'
import { handlers } from '../commands/keyboard'
import { depths, assemble, usage, type Depth, type Fragment, type Segment } from '../domain/lab'
import { history, reply } from '../mocks/lab'
import ActorLab from './ActorLab.vue'
import CapabilityLab from './CapabilityLab.vue'
import BlindTrial from './BlindTrial.vue'
import GraphSyncDialog from './GraphSyncDialog.vue'
import './lab.css'

const mode = labMode
const blind = computed(() => mode.value === 'blind')
const selected = labSelectedVariant
const raw = labRawPreview
const active = computed(() => variants.value[selected.value])
const rows = computed(() => variants.value.map((v) => assemble(v.parts, history, labInput.value)))
const current = computed(() => rows.value[selected.value])
const last = ref(rows.value.map((r) => clone(r.slice(0, -2))))
const meters = computed(() => rows.value.map((r, i) => usage(r, last.value[i])))
const meter = computed(() => meters.value[selected.value])

// Use one ink per meaning in the editor, token meter and assembled message list.
const tones: Record<Depth | Segment['role'], string> = {
  system: 'var(--plum)',
  d2: 'var(--yellow)',
  d1: 'var(--rose)',
  d0: 'var(--orange)',
  user: 'var(--blue)',
  assistant: 'var(--teal)',
}
const toneFor = (s: Segment) => tones[s.depth ?? s.role]
const captions = ['固定前缀', '最近两轮之前', '上一轮之前', '本次输入之前']
const hoverPart = ref('')
const dragging = ref('')
const over = ref<Depth>()
const advOpen = ref(false)
const syncOpen = ref(false)
const syncInitialTab = ref<'import' | 'writeback'>('import')
const freshHighlight = ref(false)
let freshTimer = 0

function drop(depth: Depth, target?: string) {
  const list = active.value.parts
  const index = list.findIndex((p) => p.id === dragging.value)
  if (index >= 0 && dragging.value !== target) {
    const part = list.splice(index, 1)[0]
    part.depth = depth
    list.splice(target ? list.findIndex((p) => p.id === target) : list.length, 0, part)
    labDirty.value = true
  }
  dragging.value = ''
  over.value = undefined
}

function add() {
  active.value.parts.push({
    id: crypto.randomUUID(),
    body: '',
    active: true,
    name: '自定义片段',
    depth: 'd0',
  })
  labDirty.value = true
}

const seq = ref(0)
const busy = ref(false)
const fingerprint = (i: number) => JSON.stringify([variants.value[i], labInput.value, graphId.value])

function results() {
  return variants.value.map((v, i) => ({
    ...reply(v, labInput.value, seq.value),
    ...meters.value[i],
    model: v.model,
    key: fingerprint(i),
    input: labInput.value,
  }))
}

const output = ref(results())

function run() {
  if (!labInput.value.trim() || busy.value) return
  busy.value = true
  seq.value++
  const next = results()
  last.value = clone(rows.value)
  window.setTimeout(() => {
    output.value = next
    busy.value = false
    // Gentle in-place fresh highlight without scrolling the page
    freshHighlight.value = true
    clearTimeout(freshTimer)
    freshTimer = window.setTimeout(() => {
      freshHighlight.value = false
    }, 950)
  }, 490)
}

const changes = computed(() =>
  current.value.filter((s, i) => s.text !== rows.value[1 - selected.value][i]?.text).map((s) => s.id),
)

function save() {
  if (stash('variants', variants.value)) {
    labDirty.value = false
    notify('两份实验方案已保存在本机')
  }
}

function applyGraph() {
  if (studioEmbedded.value) {
    syncInitialTab.value = 'import'
    syncOpen.value = true
    return
  }
  const graph = experimentGraph.value
  const node = graph?.nodes.find(
    (n) => n.data.kind === 'LLM' || n.data.kind === 'Decision' || n.data.kind === 'ToolLLM',
  )
  const prompt = graph?.nodes.find((n) => n.data.kind === 'Prompt')
  if (!node && !prompt) {
    notify('当前图没有可导入的模型或提示词节点')
    return
  }
  if (node) {
    active.value.model = String(node.data.params['模型'])
    active.value.temperature = Number(node.data.params['温度'] ?? active.value.temperature)
    active.value.max = Number(node.data.params['最大输出'] ?? active.value.max)
  }
  const style = active.value.parts.find((p) => p.id === 's')
  if (prompt && style) {
    style.depth = prompt.data.params['深度'] as Depth
    style.body =
      String(prompt.data.params['模板']) + '。' + style.body.replace(/^(傲娇语气|克制关心|日常闲聊)。/, '')
  }
  notify('已将图上的参数读入当前方案')
}

function openSync(initialTab: 'import' | 'writeback') {
  advOpen.value = false
  syncInitialTab.value = initialTab
  syncOpen.value = true
}

function remove(p: Fragment) {
  active.value.parts = active.value.parts.filter((item) => item !== p)
  labDirty.value = true
}

watch(
  variants,
  () => {
    labDirty.value = true
  },
  { deep: true },
)

watch(blind, () => {
  dragging.value = ''
  over.value = undefined
})

const rightPanelLabel = computed(() => {
  if (mode.value === 'actor') return 'Actor 快照'
  if (mode.value === 'capability') return '决策回填'
  return '组装预览'
})

useWorkspaceLifecycle(
  () => {
    // If user jumped here from a specific Graph node, offer import dialog cleanly once
    if (studioEmbedded.value && experimentSourceNodeId.value) {
      mode.value = 'prompt'
      syncInitialTab.value = 'import'
      syncOpen.value = true
    }
    handlers.lab = (cmd) => {
      if (syncOpen.value) {
        if (cmd === 'cancel') syncOpen.value = false
        return !!cmd
      }
      if (cmd === 'cancel' && blind.value) {
        mode.value = 'prompt'
        return true
      }
      if (mode.value !== 'prompt') return false
      if (cmd === 'run') run()
      else if (cmd === 'save') save()
      else return false
      return true
    }
  },
  () => {
    clearTimeout(freshTimer)
    handlers.lab = undefined
  },
)
</script>

<template>
  <div class="page studio-scope" :class="{ 'lab-l2': studioEmbedded }">
    <!-- Unified Floating Top Toolbar -->
    <Teleport v-if="workspace === 'lab'" to="#primary">
      <template v-if="studioEmbedded">
        <!-- 3 Parallel Lab Entries (Blind Trial enters ONLY from A/B Comparison area) -->
        <button :class="{ on: mode === 'prompt' || blind }" @click="mode = 'prompt'">
          <FlaskConical class="sm" />
          提示词实验
        </button>
        <button :class="{ on: mode === 'actor' }" @click="mode = 'actor'">
          <ScanFace class="sm" />
          角色观察
        </button>
        <button :class="{ on: mode === 'capability' }" @click="mode = 'capability'">
          <Boxes class="sm" />
          能力沙盒
        </button>
        <span v-if="mode === 'prompt' || blind" class="divider" />
      </template>

      <template v-if="mode === 'prompt'">
        <button class="wide" @click="save">
          <Save class="sm" />
          保存
        </button>
        <button class="primary" :disabled="busy || !labInput.trim()" @click="run">
          <Play fill="currentColor" class="sm" />
          {{ busy ? '生成中…' : '运行对比' }}
        </button>
      </template>
      <button v-else-if="blind" class="primary" @click="mode = 'prompt'">
        结束盲测
      </button>
      <button v-else-if="!studioEmbedded" class="primary" @click="mode = 'prompt'">
        返回提示词实验
      </button>

      <template v-if="studioEmbedded && !blind">
        <span class="divider" />
        <button
          :class="{ on: studioLayout.labPreviewOpen }"
          :aria-pressed="studioLayout.labPreviewOpen"
          title="展开或收起右侧预览  Ctrl+\"
          @click="studioLayout.labPreviewOpen = !studioLayout.labPreviewOpen"
        >
          <Eye class="sm" />
          {{ rightPanelLabel }}
        </button>
      </template>
    </Teleport>

    <!-- Standalone Mode Tools Bar (Preserved for standalone apps/studio tests) -->
    <div v-if="!studioEmbedded" class="tools">
      <button :class="{ on: mode === 'prompt' }" @click="mode = 'prompt'">
        <FlaskConical />
        提示词实验
      </button>
      <button :class="{ on: blind }" @click="mode = 'blind'">
        <EyeOff />
        匿名盲测
      </button>
      <button :class="{ on: mode === 'actor' }" @click="mode = 'actor'">
        <ScanFace />
        角色观察
      </button>
      <button :class="{ on: mode === 'capability' }" @click="mode = 'capability'">
        <Boxes />
        能力沙盒
      </button>
      <template v-if="mode === 'prompt'">
        <span class="divider" />
        <button @click="openWorkspace('graph')">
          <Workflow />
          {{ graphNames[graphId] }}
          <ChevronRight class="sm" />
        </button>
        <button class="wide" @click="applyGraph">读入节点参数</button>
      </template>
      <div class="grow" />
      <span class="muted">模拟实验数据</span>
    </div>

    <ActorLab v-if="mode === 'actor'" />
    <CapabilityLab v-else-if="mode === 'capability'" />
    <BlindTrial v-else-if="blind" />

    <!-- EMBEDDED L2 LAYOUT: Compact Inline Model Bar -> A/B Compare Top -> Injection Layers Bottom + Right Floating Preview -->
    <template v-else-if="studioEmbedded">
      <div class="l2-shell">
        <!-- Fixed Compact Single-Row Model Params & Graph Bridge Bar -->
        <div class="l2-params-bar">
          <div class="row l2-variant-seg">
            <button
              v-for="(_, i) in variants"
              :key="i"
              type="button"
              :class="{ on: selected === i }"
              @click="selected = i"
            >
              方案 {{ i ? 'B' : 'A' }}
            </button>
          </div>

          <select v-model="active.model" aria-label="选择模型" class="l2-model-select">
            <option v-for="m in models" :key="m">{{ m }}</option>
          </select>

          <label class="l2-inline-ctl">
            <span>Temp</span>
            <input v-fill type="range" min="0" max="2" step=".01" v-model.number="active.temperature" />
            <output>{{ active.temperature.toFixed(2) }}</output>
          </label>

          <label class="l2-inline-ctl">
            <span>Top P</span>
            <input v-fill type="range" min="0" max="1" step=".01" v-model.number="active.topP" />
            <output>{{ active.topP.toFixed(2) }}</output>
          </label>

          <label class="l2-inline-ctl compact">
            <span>Max</span>
            <select v-model.number="active.max" aria-label="最大输出">
              <option v-for="n in [16, 32, 128, 256, 512, 1024]" :key="n">{{ n }}</option>
            </select>
          </label>

          <div class="grow" />

          <LPopover v-model:open="advOpen" side="bottom" align="end" width-class="w-64">
            <template #trigger>
              <button type="button" class="small outline" title="进阶参数与图节点同步">
                <SlidersHorizontal class="sm" />
                图衔接
              </button>
            </template>
            <div class="studio-scope l2-adv-pop">
              <div class="l2-adv-head">
                <Workflow class="sm" />
                <span>{{ graphNames[graphId] }}</span>
              </div>
              <button type="button" class="outline" @click="openSync('import')">
                从图节点读入至 A / B…
              </button>
              <button type="button" class="outline" @click="openSync('writeback')">
                写回来源节点（变更对比）…
              </button>
              <hr />
              <button
                type="button"
                @click="
                  () => {
                    variants[1 - selected] = clone(active)
                    advOpen = false
                    notify('已复制当前方案至另一方案')
                  }
                "
              >
                <Copy class="sm" />
                复制方案 {{ selected ? 'B → A' : 'A → B' }}
              </button>
              <button
                type="button"
                @click="
                  () => {
                    advOpen = false
                    openWorkspace('graph')
                  }
                "
              >
                <Workflow class="sm" />
                返回节点画布
              </button>
            </div>
          </LPopover>
        </div>

        <!-- Independent Upper Pane: Test Input + A/B Comparison (In-Place Fresh Highlight, ZERO Auto-Scroll) -->
        <section class="l2-compare-pane">
          <div class="l2-input-row">
            <textarea
              v-model="labInput"
              rows="2"
              aria-label="实验输入"
              placeholder="输入测试消息（chat.message）…"
            />
            <button type="button" class="outline small l2-blind-btn" @click="mode = 'blind'">
              <EyeOff class="sm" />
              匿名盲测
              <ArrowRight class="sm" />
            </button>
          </div>

          <div class="l2-answers">
            <article
              v-for="(o, i) in output"
              :key="i"
              class="l2-answer"
              :class="{ active: selected === i, fresh: freshHighlight }"
              @click="selected = i"
            >
              <div class="row l2-answer-head">
                <b :class="i ? 'model-b' : ''">{{ i ? 'B' : 'A' }}</b>
                <strong>{{ o.model }}</strong>
                <span class="grow" />
                <small v-if="o.key !== fingerprint(i)" class="amber">已变更</small>
                <small v-else class="muted">{{ o.ms }} ms</small>
              </div>
              <p>{{ busy ? '生成中…' : o.text }}</p>
              <div class="row muted l2-answer-meta">
                <span>↑ {{ o.total }} · ↓ {{ o.output }} tokens</span>
                <span>缓存 {{ o.hit.toFixed(1) }}%</span>
              </div>
            </article>
          </div>
        </section>

        <!-- Independent Lower Pane: Injection Layers Editor -->
        <section class="l2-injections-pane">
          <div class="l2-sec-head">
            <Layers3 class="sm" />
            <h3>注入层 · 方案 {{ selected ? 'B' : 'A' }}</h3>
            <small class="muted">按完整 Turn 回溯，拖动调整深度</small>
            <div class="grow" />
            <button type="button" class="outline small" @click="add">
              <Plus class="sm" />
              片段
            </button>
          </div>

          <div class="l2-injections-scroll">
            <div
              v-for="(d, i) in depths"
              :key="d"
              class="depth"
              :class="{ over: over === d }"
              :style="{ '--tone': tones[d] }"
              :data-depth="d"
              @dragover.prevent="over = d"
              @drop.prevent="drop(d)"
            >
              <div class="row depth-head">
                <strong>{{ d }}</strong>
                {{ captions[i] }}
                <span class="grow" />
                <small>{{ active.parts.filter((p) => p.depth === d && p.active).length }} 段</small>
              </div>
              <article
                v-for="p in active.parts.filter((p) => p.depth === d)"
                :key="p.id"
                :data-part="p.id"
                :class="{ traced: hoverPart === p.id }"
                @mouseenter="hoverPart = p.id"
                @mouseleave="hoverPart = ''"
                @focusin="hoverPart = p.id"
                @focusout="hoverPart = ''"
                draggable="true"
                @dragstart="
                  (event: DragEvent) => {
                    dragging = p.id
                    event.dataTransfer?.setData('text/plain', p.id)
                  }
                "
                @dragend="
                  () => {
                    over = undefined
                    dragging = ''
                  }
                "
                @drop.stop.prevent="drop(d, p.id)"
              >
                <div class="row">
                  <GripVertical class="sm" />
                  <input class="grow" aria-label="片段名称" v-model="p.name" />
                  <select aria-label="注入深度" v-model="p.depth">
                    <option v-for="opt in depths" :key="opt">{{ opt }}</option>
                  </select>
                  <input type="checkbox" v-model="p.active" title="启用片段" />
                  <button class="small" @click="remove(p)" title="移除片段"><Trash2 class="sm" /></button>
                </div>
                <textarea
                  v-model="p.body"
                  :aria-label="p.name"
                  :disabled="!p.active"
                  rows="2"
                  placeholder="输入注入内容"
                />
              </article>
              <p v-if="!active.parts.some((p) => p.depth === d)" class="blank">拖入片段</p>
            </div>
          </div>
        </section>
      </div>

      <!-- Right 400px Floating Assembled Context Preview (Default Open, Independently Collapsible) -->
      <Teleport v-if="workspace === 'lab' && mode === 'prompt'" to="#studio-right-panel">
        <div class="l2-preview-pane">
          <header class="l2-preview-head">
            <ScanText class="sm" />
            <h2>组装预览</h2>
            <small class="muted">方案 {{ selected ? 'B' : 'A' }}</small>
            <div class="grow" />
            <button type="button" class="small" :class="{ on: raw }" @click="raw = !raw">
              <Braces class="sm" />
              JSON
            </button>
            <button
              type="button"
              class="icon small"
              aria-label="收起组装预览"
              title="收起预览"
              @click="studioLayout.labPreviewOpen = false"
            >
              <X class="sm" />
            </button>
          </header>

          <div class="l2-preview-scroll assembled">
            <div class="meter">
              <div class="row">
                <strong>{{ meter.total.toLocaleString() }}</strong>
                <span>/ 8,192 tokens</span>
                <div class="grow" />
                <span>
                  缓存命中
                  <b class="accent">{{ meter.hit.toFixed(1) }}%</b>
                </span>
              </div>
              <div class="meter-strip">
                <i
                  v-for="s in current"
                  :key="s.id"
                  :title="s.name + ' · ' + s.tokens"
                  :style="{
                    width: (s.tokens / 8192) * 100 + '%',
                    background: toneFor(s),
                  }"
                />
              </div>
              <div class="row muted">
                <small>上下文占用 {{ (meter.total / 81.92).toFixed(1) }}%</small>
                <div class="grow" />
                <small>可复用前缀 {{ meter.cached }} tokens</small>
              </div>
            </div>

            <pre v-if="raw">{{
              JSON.stringify(
                {
                  model: active.model,
                  temperature: active.temperature,
                  top_p: active.topP,
                  max_tokens: active.max,
                  messages: current.map((s) => ({ role: s.role, content: s.text })),
                },
                null,
                2,
              )
            }}</pre>
            <template v-else>
              <div class="row diff">
                <GitCompareArrows class="sm" />
                与方案 {{ selected ? 'A' : 'B' }} 相比，{{ changes.length }} 处不同
              </div>
              <div
                v-for="s in current"
                :key="s.id"
                class="segment"
                :class="{ changed: changes.includes(s.id), traced: s.depth && hoverPart === s.id }"
                @mouseenter="hoverPart = s.depth ? s.id : ''"
                @mouseleave="hoverPart = ''"
                :style="{ '--tone': toneFor(s) }"
              >
                <div class="row">
                  <strong>{{ s.role }}</strong>
                  <span>{{ s.name }}</span>
                  <small class="depth-tag" v-if="s.depth && s.depth !== 'system'">{{ s.depth }}</small>
                  <span class="grow" />
                  <small>{{ s.tokens }} tokens</small>
                </div>
                <p>{{ s.text }}</p>
              </div>
            </template>
          </div>
        </div>
      </Teleport>
    </template>

    <!-- STANDALONE 3-COLUMN LAB GRID (Preserves 100% compatibility with standalone apps/studio tests) -->
    <div v-else class="lab-grid">
      <section class="injections">
        <header class="pane-title">
          <Layers3 />
          <h2>注入层</h2>
          <div class="grow" />
          <button
            class="icon"
            @click="
              () => {
                variants[1 - selected] = clone(active)
                notify('已复制至另一方案')
              }
            "
            title="覆盖另一方案"
          >
            <Copy />
          </button>
          <button class="outline small" @click="add">
            <Plus />
            片段
          </button>
        </header>
        <div class="lab-scroll">
          <div class="row variants">
            <button v-for="(v, i) in variants" :key="i" :class="{ on: selected === i }" @click="selected = i">
              方案 {{ i ? 'B' : 'A' }}
              <small>{{ v.model }}</small>
            </button>
          </div>
          <div
            v-for="(d, i) in depths"
            :key="d"
            class="depth"
            :class="{ over: over === d }"
            :style="{ '--tone': tones[d] }"
            :data-depth="d"
            @dragover.prevent="over = d"
            @drop.prevent="drop(d)"
          >
            <div class="row depth-head">
              <strong>{{ d }}</strong>
              {{ captions[i] }}
              <span class="grow" />
              <small>{{ active.parts.filter((p) => p.depth === d && p.active).length }} 段</small>
            </div>
            <article
              v-for="p in active.parts.filter((p) => p.depth === d)"
              :key="p.id"
              :data-part="p.id"
              :class="{ traced: hoverPart === p.id }"
              @mouseenter="hoverPart = p.id"
              @mouseleave="hoverPart = ''"
              @focusin="hoverPart = p.id"
              @focusout="hoverPart = ''"
              draggable="true"
              @dragstart="
                (event: DragEvent) => {
                  dragging = p.id
                  event.dataTransfer?.setData('text/plain', p.id)
                }
              "
              @dragend="
                () => {
                  over = undefined
                  dragging = ''
                }
              "
              @drop.stop.prevent="drop(d, p.id)"
            >
              <div class="row">
                <GripVertical />
                <input class="grow" aria-label="片段名称" v-model="p.name" />
                <select aria-label="注入深度" v-model="p.depth">
                  <option v-for="opt in depths" :key="opt">{{ opt }}</option>
                </select>
                <input type="checkbox" v-model="p.active" title="启用片段" />
                <button class="small" @click="remove(p)" title="移除片段"><Trash2 /></button>
              </div>
              <textarea
                v-model="p.body"
                :aria-label="p.name"
                :disabled="!p.active"
                rows="2"
                placeholder="输入注入内容"
              />
            </article>
            <p v-if="!active.parts.some((p) => p.depth === d)" class="blank">拖入片段</p>
          </div>
        </div>
      </section>
      <section class="assembled">
        <header class="pane-title">
          <ScanText />
          <h2>组装预览</h2>
          <small>方案 {{ selected ? 'B' : 'A' }}</small>
          <div class="grow" />
          <button class="small" :class="{ on: raw }" @click="raw = !raw">
            <Braces />
            请求 JSON
          </button>
        </header>
        <div class="lab-scroll">
          <div class="meter">
            <div class="row">
              <strong>{{ meter.total.toLocaleString() }}</strong>
              / 8,192 tokens
              <div class="grow" />
              <span>
                缓存命中　
                <b class="accent">{{ meter.hit.toFixed(1) }}%</b>
              </span>
            </div>
            <div class="meter-strip">
              <i
                v-for="s in current"
                :key="s.id"
                :title="s.name + ' · ' + s.tokens"
                :style="{
                  width: (s.tokens / 8192) * 100 + '%',
                  background: toneFor(s),
                }"
              />
            </div>
            <div class="row muted">
              <small>上下文占用 {{ (meter.total / 81.92).toFixed(1) }}%</small>
              <div class="grow" />
              <small>可复用前缀 {{ meter.cached }} tokens</small>
            </div>
          </div>
          <pre v-if="raw">{{
            JSON.stringify(
              {
                model: active.model,
                temperature: active.temperature,
                top_p: active.topP,
                max_tokens: active.max,
                messages: current.map((s) => ({ role: s.role, content: s.text })),
              },
              null,
              2,
            )
          }}</pre>
          <template v-else>
            <div class="row diff">
              <GitCompareArrows />
              与方案 {{ selected ? 'A' : 'B' }} 相比，{{ changes.length }} 个位置内容不同
            </div>
            <div
              v-for="s in current"
              :key="s.id"
              class="segment"
              :class="{ changed: changes.includes(s.id), traced: s.depth && hoverPart === s.id }"
              @mouseenter="hoverPart = s.depth ? s.id : ''"
              @mouseleave="hoverPart = ''"
              :style="{ '--tone': toneFor(s) }"
            >
              <div class="row">
                <strong>{{ s.role }}</strong>
                <span>{{ s.name }}</span>
                <small class="depth-tag" v-if="s.depth && s.depth !== 'system'">{{ s.depth }}</small>
                <span class="grow" />
                <small>{{ s.tokens }} tokens</small>
              </div>
              <p>{{ s.text }}</p>
            </div>
          </template>
        </div>
      </section>
      <section class="compare">
        <header class="pane-title">
          <SlidersHorizontal />
          <h2>生成参数</h2>
          <small>方案 {{ selected ? 'B' : 'A' }}</small>
        </header>
        <div class="lab-scroll">
          <div class="params">
            <label>
              模型
              <select v-model="active.model">
                <option v-for="m in models" :key="m">{{ m }}</option>
              </select>
            </label>
            <label>
              Temperature
              <input v-fill type="range" min="0" max="2" step=".01" v-model.number="active.temperature" />
              <b>{{ active.temperature.toFixed(2) }}</b>
            </label>
            <label>
              Top P
              <input v-fill type="range" min="0" max="1" step=".01" v-model.number="active.topP" />
              <b>{{ active.topP.toFixed(2) }}</b>
            </label>
            <label>
              最大输出
              <select v-model.number="active.max">
                <option v-for="n in [16, 32, 128, 256, 512, 1024]" :key="n">{{ n }}</option>
              </select>
            </label>
          </div>
          <div class="row experiment">
            <h2>实验输入</h2>
            <div class="grow" />
            <small>chat.message</small>
          </div>
          <textarea v-model="labInput" rows="3" aria-label="实验输入" />
          <div class="row experiment">
            <h2>输出对比</h2>
            <div class="grow" />
            <button class="small" @click="mode = 'blind'">
              匿名盲测
              <ArrowRight />
            </button>
          </div>
          <article class="answer" v-for="(o, i) in output" :key="i">
            <div class="row">
              <b :class="i ? 'model-b' : ''">{{ i ? 'B' : 'A' }}</b>
              <strong>{{ o.model }}</strong>
              <span class="grow" />
              <small v-if="o.key !== fingerprint(i)" class="amber">参数或输入已更改</small>
              <small v-else>模拟结果</small>
            </div>
            <p>{{ busy ? '生成中…' : o.text }}</p>
            <small v-if="o.input !== labInput">上次输入　{{ o.input }}</small>
            <div class="row muted">
              {{ o.ms }} ms
              <span />
              ↑ {{ o.total }}　↓ {{ o.output }} tokens
              <span />
              缓存 {{ o.hit.toFixed(1) }}%
            </div>
          </article>
        </div>
      </section>
    </div>

    <footer v-if="!studioEmbedded">
      <span v-if="mode === 'prompt'">深度按完整 Turn 回溯，d0 紧邻当前输入　·　拖动调整顺序</span>
      <div class="grow" />
      <span>隔离会话　/　不写入角色经历</span>
    </footer>

    <GraphSyncDialog
      v-model:open="syncOpen"
      :initial-variant="selected"
      :initial-tab="syncInitialTab"
    />
  </div>
</template>
