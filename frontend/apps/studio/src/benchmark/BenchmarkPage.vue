<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import {
  ChartNoAxesCombined,
  Logs,
  SlidersHorizontal,
  Pause,
  Play,
  Square,
  Plus,
  ChevronRight,
  ChevronLeft,
  Filter,
  Download,
  Check,
  History,
  LayoutGrid,
  Maximize2,
  FlaskConical,
  PanelRight,
  Columns3,
} from 'lucide-vue-next'
import {
  metrics,
  labels,
  unitOf,
  fmt,
  stats,
  success,
  sum,
  statuses,
  type Metric,
  type Trial,
} from '../domain/benchmark'
import type { LabLoadSource } from '../domain/benchmarkLabBridge'
import { studioEmbedded, workspace } from '../stores/studio'
import { studioLayout } from '../stores/layout'
import { useWorkspaceLifecycle } from '../composables/useLifecycle'
import { handlers } from '../commands/keyboard'
import { useJob } from './useJob'
import Chart from './Chart.vue'
import PlanEditor from './PlanEditor.vue'
import RunDetail from './RunDetail.vue'
import LoadToLabDialog from './LoadToLabDialog.vue'
import './benchmark.css'

const { job, draft, archive, reopen, queue, rows, active, budget, start, control } = useJob()
const colors = ['var(--series-a)', 'var(--series-b)', 'var(--series-c)', 'var(--series-d)']
const highlight = ref<number>()
const panels = [
  ['结果分析', ChartNoAxesCombined],
  ['运行记录', Logs],
  ['实验配置', SlidersHorizontal],
] as const

const chartKinds = [
  ['line', '多轮趋势'],
  ['bars', '能力维度'],
  ['hist', '样本分布'],
  ['scatter', '成本与质量'],
] as const
type ChartKind = (typeof chartKinds)[number][0]

const tab = ref(job.value.state === '已完成' ? 0 : 1)
// Round 4 decision: Embedded B2 defaults to 'quality' (综合质量); standalone preserves Astra's 'persona' default
const metric = ref<Metric>(studioEmbedded.value ? 'quality' : 'persona')
const singleKind = ref<ChartKind>('line')
const showQuantiles = ref(false)
const groups = ref(job.value.plan.groups.map((_, i) => i))
const scene = ref(''),
  status = ref(''),
  page = ref(0),
  query = ref('')
const detail = shallowRef<Trial[]>([])
const detailRef = ref<InstanceType<typeof RunDetail> | null>(null)
const loadDialogOpen = ref(false)
const loadSource = ref<LabLoadSource | null>(null)

const scenes = computed(() => [...new Set(queue.value.map((t) => t.scene))])
const filtered = computed(() =>
  rows.value.filter((t) => groups.value.includes(t.group) && (!scene.value || scene.value === t.scene)),
)
const sample = computed(() =>
  filtered.value
    .filter(
      (t) =>
        (!status.value || status.value === t.status) &&
        (!query.value ||
          (t.id + t.input + t.output + t.scene).toLowerCase().includes(query.value.toLowerCase())),
    )
    .reverse(),
)
const totals = computed(() =>
  groups.value.map((i) => ({
    i,
    ...stats(
      filtered.value.filter((t) => t.group === i),
      metric.value,
    ),
  })),
)

const lowerIsBetter = computed(() => metric.value === 'latency' || metric.value === 'ttft' || metric.value === 'cost')

const leadingStat = computed(() => {
  const valid = totals.value.filter((t) => Number.isFinite(t.avg))
  if (!valid.length) return null
  return valid.reduce((best, cur) => {
    if (lowerIsBetter.value) return cur.avg < best.avg ? cur : best
    return cur.avg > best.avg ? cur : best
  })
})

const byPage = computed(() => sample.value.slice(page.value * 50, page.value * 50 + 50))
const locked = computed(() => !['已取消', '已完成'].includes(job.value.state))
const successCount = computed(() => filtered.value.filter(success).length)
const overallSuccessRate = computed(() =>
  filtered.value.length ? (100 * successCount.value) / filtered.value.length : 0,
)
const totalInputTokens = computed(() => sum(filtered.value, 'inputTokens'))
const totalCachedTokens = computed(() => sum(filtered.value, 'cached'))
const overallCacheHit = computed(() =>
  totalInputTokens.value ? (100 * totalCachedTokens.value) / totalInputTokens.value : 0,
)
const totalCost = computed(() => sum(filtered.value, 'cost'))
const tokens = computed(() => totalInputTokens.value + sum(filtered.value, 'outputTokens'))
const progress = computed(() => (100 * job.value.done) / queue.value.length)

function toggle(i: number) {
  const list = groups.value
  if (!list.includes(i)) list.push(i)
  else if (list.length > 1) list.splice(list.indexOf(i), 1)
  list.sort()
}

function launch() {
  start()
  reset(1)
}

function load(e: Event) {
  const select = e.target as HTMLSelectElement
  if (!select.value) return
  reopen(Number(select.value))
  select.value = ''
  reset(0)
}

function reset(i: number) {
  tab.value = i
  groups.value = job.value.plan.groups.map((_, idx) => idx)
  scene.value = ''
  query.value = ''
  status.value = ''
  page.value = 0
}

function inspect(list: Trial[]) {
  detail.value = list
  if (studioEmbedded.value && list.length) {
    studioLayout.benchmarkDetailOpen = true
  }
}

function closeDetail() {
  if (studioEmbedded.value) {
    studioLayout.benchmarkDetailOpen = false
  } else {
    detail.value = []
  }
}

function toggleDetailPanel() {
  const next = !studioLayout.benchmarkDetailOpen
  if (next && !detail.value.length) {
    const first = tab.value === 1 ? sample.value[0] : filtered.value[0]
    if (first) detail.value = [first]
  }
  studioLayout.benchmarkDetailOpen = next
}

function togglePlanEditor() {
  if (tab.value === 2) {
    tab.value = 0
  } else {
    if (studioEmbedded.value) studioLayout.benchmarkDetailOpen = false
    tab.value = 2
  }
}

function openReproduceSample(trial: Trial) {
  const scheme = job.value.plan.groups[trial.group]
  if (!scheme) return
  loadSource.value = {
    kind: 'sample',
    trial,
    scheme,
    dataset: job.value.plan.dataset,
    groupIndex: trial.group,
  }
  loadDialogOpen.value = true
}

function openReproduceGroup(groupIndex: number) {
  const scheme = job.value.plan.groups[groupIndex]
  if (!scheme) return
  const groupTrials = filtered.value.filter((t) => t.group === groupIndex)
  loadSource.value = {
    kind: 'group',
    scheme,
    dataset: job.value.plan.dataset,
    groupIndex,
    sampleInput: groupTrials[0]?.input,
    sampleCount: groupTrials.length,
  }
  loadDialogOpen.value = true
}

function download() {
  const a = document.createElement('a')
  const data = {
    simulated: true,
    plan: job.value.plan,
    samples: tab.value === 1 ? sample.value : filtered.value,
  }
  a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
  a.download = 'lunia-benchmark.json'
  a.click()
  URL.revokeObjectURL(a.href)
}

watch([scene, status, groups, query], () => (page.value = 0), { deep: true })

watch(
  () => studioLayout.benchmarkDetailOpen,
  (isOpen) => {
    if (studioEmbedded.value && isOpen && !detail.value.length) {
      const first = tab.value === 1 ? sample.value[0] : filtered.value[0]
      if (first) detail.value = [first]
    }
  },
  { immediate: true },
)

function onArrowKey(e: KeyboardEvent) {
  if (!studioEmbedded.value || workspace.value !== 'benchmark') return
  if (loadDialogOpen.value || !studioLayout.benchmarkDetailOpen || detail.value.length <= 1) return
  const target = e.target as HTMLElement | null
  if (target?.closest('input, textarea, select, [contenteditable]')) return
  if (e.key === 'ArrowLeft') {
    e.preventDefault()
    detailRef.value?.step(-1)
  } else if (e.key === 'ArrowRight') {
    e.preventDefault()
    detailRef.value?.step(1)
  }
}

useWorkspaceLifecycle(
  () => {
    window.addEventListener('keydown', onArrowKey)
    handlers.benchmark = (cmd) => {
      if (loadDialogOpen.value) {
        if (cmd === 'cancel') loadDialogOpen.value = false
        return !!cmd
      }
      if (studioEmbedded.value && studioLayout.benchmarkDetailOpen) {
        if (cmd === 'cancel') {
          studioLayout.benchmarkDetailOpen = false
          return true
        }
      } else if (!studioEmbedded.value && detail.value.length) {
        if (cmd === 'cancel') detail.value = []
        return true
      }
      if (cmd === 'pause' && locked.value) {
        control(active.value ? '已暂停' : '运行中')
        return true
      }
      if (cmd === 'stop' && locked.value) {
        control('已取消')
        return true
      }
      return false
    }
  },
  () => {
    window.removeEventListener('keydown', onArrowKey)
    handlers.benchmark = undefined
  },
)
</script>
<template>
  <div class="page benchmark studio-scope" :class="{ 'bench-b2': studioEmbedded }">
    <!-- Unified Floating Top Toolbar -->
    <Teleport v-if="workspace === 'benchmark'" to="#primary">
      <template v-if="studioEmbedded">
        <button type="button" :class="{ on: tab === 0 }" @click="tab = 0">
          <ChartNoAxesCombined class="sm" />
          结果分析
        </button>
        <button type="button" :class="{ on: tab === 1 }" @click="tab = 1">
          <Logs class="sm" />
          运行记录
        </button>
        <span class="divider" />
        <select
          class="b2-dataset-select"
          aria-label="实验集与历史"
          :disabled="locked"
          @change="load"
        >
          <option value="">
            {{ tab === 2 ? draft.dataset : job.plan.dataset }} · ×{{ tab === 2 ? draft.repeats : job.plan.repeats }}
          </option>
          <option v-for="(item, i) in archive" :key="item.started ?? 0" :value="i">
            {{ item.started ? new Date(item.started).toLocaleString() : '初始示例' }} ·
            {{ item.plan.dataset }} · {{ item.state }}
          </option>
        </select>
        <span class="divider" />
      </template>

      <button type="button" class="wide" title="导出当前筛选记录" @click="download">
        <Download class="sm" />
        导出
      </button>
      <button type="button" class="primary" @click="togglePlanEditor">
        <Plus v-if="tab !== 2" class="sm" />
        {{ tab === 2 ? '返回分析' : '新建实验' }}
      </button>

      <template v-if="studioEmbedded && tab !== 2">
        <span class="divider" />
        <button
          type="button"
          :class="{ on: studioLayout.benchmarkDetailOpen }"
          :aria-pressed="studioLayout.benchmarkDetailOpen"
          title="展开或收起右侧样本详情  Ctrl+\"
          @click="toggleDetailPanel"
        >
          <PanelRight class="sm" />
          样本详情
        </button>
      </template>
    </Teleport>

    <!-- STANDALONE TOOLS BAR (Preserved for standalone apps/studio tests) -->
    <div v-if="!studioEmbedded" class="tools">
      <button v-for="([name, icon], i) in panels" :key="name" :class="{ on: i === tab }" @click="tab = i">
        <component :is="icon" />
        {{ name }}
      </button>
      <span class="divider" />
      <strong>{{ tab === 2 ? draft.dataset : job.plan.dataset }}</strong>
      <small>× {{ tab === 2 ? draft.repeats : job.plan.repeats }} 次</small>
      <select v-if="archive.length" aria-label="实验历史" :disabled="locked" @change="load">
        <option value="">实验历史</option>
        <option v-for="(item, i) in archive" :key="item.started ?? 0" :value="i">
          {{ item.started ? new Date(item.started).toLocaleString() : '初始示例' }} ·
          {{ item.plan.dataset }} · {{ item.state }}
        </option>
      </select>
      <div class="grow" />
      <button @click="tab = 1">
        <History />
        {{ job.state }}　{{ job.done }} / {{ queue.length }}
      </button>
      <span class="divider" />
      <span class="muted">模拟实验数据</span>
    </div>

    <!-- PLAN EDITOR (Tab 2) -->
    <PlanEditor v-if="tab === 2" v-model="draft" :locked="locked" @start="launch" />

    <!-- ======================================================================
         EMBEDDED B2 CENTERED 3-ZONE ARCHITECTURE (Unified SPA Mode)
         ====================================================================== -->
    <template v-else-if="studioEmbedded">
      <!-- Live Queue Control Bar (Tab 1 or whenever actively running/paused) -->
      <div v-if="tab === 1 || locked" class="run-bar b2-run-bar">
        <div class="row">
          <h2>任务队列 · {{ progress.toFixed(1) }}%</h2>
          <small>
            {{ job.done }} / {{ queue.length }} 已结算 · 并发 {{ job.plan.parallel }}
          </small>
          <div class="grow" />
          <span class="b2-mono">¥{{ job.spent.toFixed(4) }} / {{ job.plan.budget }}</span>
          <label class="row" v-if="!active && job.state !== '已完成'">
            新预算
            <input type="number" step=".1" v-model.number="budget" />
          </label>
          <button type="button" class="outline small" v-if="active" @click="control('已暂停')">
            <Pause class="sm" />
            暂停
          </button>
          <button
            type="button"
            class="outline small"
            v-else-if="job.state !== '已完成'"
            :disabled="!budget || budget < job.spent"
            @click="control('运行中')"
          >
            <Play class="sm" />
            {{ job.state === '已暂停' ? '继续' : '断点续接' }}
          </button>
          <button type="button" class="small" v-if="locked" @click="control('已取消')">
            <Square class="sm" />
            取消
          </button>
        </div>
        <div class="progress"><i :style="{ width: progress + '%' }" /></div>
      </div>

      <!-- Compact Filters Bar -->
      <div class="filters b2-filters row">
        <button
          v-for="(g, i) in job.plan.groups"
          :key="i"
          type="button"
          :class="{ off: !groups.includes(i) }"
          :title="[g.graph, g.prompt, 'T ' + g.temperature, 'Top P ' + g.topP].join(' · ')"
          @mouseenter="highlight = i"
          @mouseleave="highlight = undefined"
          @click="toggle(i)"
        >
          <span class="swatch" :style="{ background: colors[i] }"><Check v-if="groups.includes(i)" /></span>
          <b>{{ 'ABCD'[i] }}</b>
          {{ g.model }}
        </button>
        <div class="grow" />
        <select aria-label="场景" v-model="scene">
          <option value="">全部场景</option>
          <option v-for="s in scenes" :key="s">{{ s }}</option>
        </select>
        <template v-if="tab === 0">
          <select aria-label="分析指标" v-model="metric">
            <option v-for="m in metrics" :key="m" :value="m">{{ labels[m] }}</option>
          </select>
          <div class="b2-view-seg" role="group" aria-label="图表视图切换">
            <button
              type="button"
              :class="{ on: studioLayout.benchmarkChartMode === 'single' }"
              title="单图专注"
              @click="studioLayout.benchmarkChartMode = 'single'"
            >
              <Maximize2 class="sm" />
              单图
            </button>
            <button
              type="button"
              :class="{ on: studioLayout.benchmarkChartMode === 'grid' }"
              title="四图总览"
              @click="studioLayout.benchmarkChartMode = 'grid'"
            >
              <LayoutGrid class="sm" />
              四图
            </button>
          </div>
        </template>
        <template v-else>
          <select v-model="status" aria-label="状态">
            <option value="">全部状态</option>
            <option v-for="s in statuses" :key="s">{{ s }}</option>
          </select>
          <input placeholder="搜索 ID、输入或回复…" v-model="query" />
        </template>
      </div>

      <!-- TAB 0: B2 ANALYSIS VIEW (KPI Conclusion Strip -> Single/Grid Chart -> Compact Summary Table) -->
      <div v-if="tab === 0" class="analysis b2-analysis">
        <!-- B2 KPI Conclusion Strip: Primary Quality + 95% CI, Secondary Success & Cache, Quiet Cost -->
        <section class="b2-kpi-strip" aria-label="核心评测结论">
          <div class="b2-kpi primary">
            <div class="b2-kpi-head">
              <span>{{ labels[metric] }}（领先组）</span>
              <span v-if="leadingStat" class="b2-lead-tag">
                <b class="group-letter" :style="{ '--series': colors[leadingStat.i] }">{{ 'ABCD'[leadingStat.i] }}</b>
                {{ job.plan.groups[leadingStat.i]?.model }}
              </span>
            </div>
            <div class="b2-kpi-val">
              <strong>{{ leadingStat ? fmt(leadingStat.avg, metric) : '—' }}</strong>
              <small>{{ unitOf(metric) }}</small>
            </div>
            <p class="b2-kpi-sub">
              95% CI：
              {{
                leadingStat && Number.isFinite(leadingStat.lower)
                  ? fmt(leadingStat.lower, metric) + ' – ' + fmt(leadingStat.upper, metric)
                  : '样本不足 4 例'
              }}
            </p>
          </div>

          <div class="b2-kpi">
            <span class="b2-kpi-label">成功率</span>
            <div class="b2-kpi-val secondary">
              <strong>{{ overallSuccessRate.toFixed(1) }}%</strong>
            </div>
            <p class="b2-kpi-sub">{{ successCount }} / {{ filtered.length }} 成功</p>
          </div>

          <div class="b2-kpi">
            <span class="b2-kpi-label">前缀缓存命中</span>
            <div class="b2-kpi-val secondary">
              <strong>{{ overallCacheHit.toFixed(1) }}%</strong>
            </div>
            <p class="b2-kpi-sub">{{ totalCachedTokens.toLocaleString() }} cached tokens</p>
          </div>

          <div class="b2-kpi quiet">
            <span class="b2-kpi-label">总成本</span>
            <div class="b2-kpi-val quiet">
              <span>¥{{ totalCost.toFixed(4) }}</span>
            </div>
            <p class="b2-kpi-sub">{{ tokens.toLocaleString() }} tokens</p>
          </div>
        </section>

        <!-- Chart Workspace: Single-Chart Focus (Default) OR 2x2 Four-Chart Overview -->
        <section class="b2-chart-box">
          <div v-if="studioLayout.benchmarkChartMode === 'single'" class="b2-single-wrap">
            <div class="b2-chart-tabs" role="tablist" aria-label="图表切换">
              <button
                v-for="[k, name] in chartKinds"
                :key="k"
                type="button"
                role="tab"
                :aria-selected="singleKind === k"
                :class="{ on: singleKind === k }"
                @click="singleKind = k"
              >
                {{ name }}
              </button>
              <div class="grow" />
              <small class="muted">点击图形查看样本</small>
            </div>
            <div
              class="charts b2-single-stage"
              :data-highlight="highlight !== undefined && groups.includes(highlight) ? highlight : undefined"
            >
              <Chart
                :key="singleKind"
                v-bind="{ kind: singleKind, groups, metric, colors }"
                :rows="filtered"
                @inspect="inspect"
                @highlight="highlight = $event"
              />
            </div>
          </div>

          <div
            v-else
            class="charts b2-grid-stage"
            :data-highlight="highlight !== undefined && groups.includes(highlight) ? highlight : undefined"
          >
            <Chart
              v-for="[kind] in chartKinds"
              :key="kind"
              v-bind="{ kind, groups, metric, colors }"
              :rows="filtered"
              @inspect="inspect"
              @highlight="highlight = $event"
            />
          </div>
        </section>

        <!-- Compact Statistical Summary Table with On-Demand SD/p50/p95 & Whole-Group Load to Lab -->
        <section class="b2-summary-sec">
          <div class="stats-title b2-stats-title row">
            <h3>统计摘要</h3>
            <span>{{ labels[metric] }} · {{ unitOf(metric) }}</span>
            <div class="grow" />
            <button
              type="button"
              class="small outline"
              :class="{ on: showQuantiles }"
              @click="showQuantiles = !showQuantiles"
            >
              <Columns3 class="sm" />
              {{ showQuantiles ? '收起 SD / p50 / p95' : '展开 SD / p50 / p95' }}
            </button>
          </div>
          <div class="table-area">
            <table>
              <thead>
                <tr>
                  <th>实验组</th>
                  <th>均值</th>
                  <template v-if="showQuantiles">
                    <th>SD</th>
                    <th>p50</th>
                    <th>p95</th>
                  </template>
                  <th>95% CI</th>
                  <th>成功率</th>
                  <th>缓存命中</th>
                  <th>成本</th>
                  <th class="b2-act-col">复现</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="s in totals"
                  :key="s.i"
                  :class="{ lit: highlight === s.i }"
                  @mouseenter="highlight = s.i"
                  @mouseleave="highlight = undefined"
                  @click="inspect(filtered.filter((t) => t.group === s.i))"
                >
                  <td>
                    <b class="group-letter" :style="{ '--series': colors[s.i] }">{{ 'ABCD'[s.i] }}</b>
                    <span class="b2-model-name">{{ job.plan.groups[s.i].model }}</span>
                  </td>
                  <td>
                    <strong>{{ fmt(s.avg, metric) }}</strong>
                  </td>
                  <template v-if="showQuantiles">
                    <td>{{ fmt(s.sd, metric) }}</td>
                    <td>{{ fmt(s.p50, metric) }}</td>
                    <td>{{ fmt(s.p95, metric) }}</td>
                  </template>
                  <td>
                    {{ Number.isFinite(s.lower) ? fmt(s.lower, metric) + ' – ' + fmt(s.upper, metric) : '—' }}
                  </td>
                  <td>{{ s.count ? s.rate.toFixed(1) + '%' : '—' }}</td>
                  <td>{{ s.count ? s.hit.toFixed(1) + '%' : '—' }}</td>
                  <td class="muted">¥{{ s.cost.toFixed(4) }}</td>
                  <td class="b2-act-col">
                    <button
                      type="button"
                      class="small outline b2-load-btn"
                      :title="`将 ${'ABCD'[s.i]} 组整组配置载入 Lab`"
                      @click.stop="openReproduceGroup(s.i)"
                    >
                      <FlaskConical class="sm" />
                      载入 Lab
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <!-- TAB 1: CONVERGED 8-COLUMN RUNS LOG -->
      <template v-else>
        <div class="table-area runs b2-runs">
          <table>
            <thead>
              <tr>
                <th>运行 ID</th>
                <th>组</th>
                <th>场景</th>
                <th>输入</th>
                <th>状态</th>
                <th>综合质量</th>
                <th>端到端</th>
                <th>成本</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="r in byPage"
                :key="r.id"
                :class="{ lit: detail[0]?.id === r.id && studioLayout.benchmarkDetailOpen }"
                @click="inspect([r])"
              >
                <td class="b2-mono">{{ r.id }}</td>
                <td :style="{ color: colors[r.group] }">
                  <b>{{ 'ABCD'[r.group] }}</b>
                </td>
                <td>{{ r.scene }}</td>
                <td class="sample-text">{{ r.input }}</td>
                <td :class="r.error ? 'bad' : 'accent'">{{ r.status }}</td>
                <td>{{ r.error ? '—' : fmt(r.quality) }}</td>
                <td>{{ r.latency }} ms</td>
                <td class="muted">¥{{ fmt(r.cost, 'cost') }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!byPage.length">没有符合条件的已结算记录</p>
        </div>
        <div class="row paging">
          <button
            v-for="s in statuses"
            :key="s"
            type="button"
            :class="{ on: status === s }"
            @click="status = status === s ? '' : s"
          >
            {{ s }}　{{ filtered.filter((r) => r.status === s).length }}
          </button>
          <div class="grow" />
          共 {{ sample.length }} 条
          <button type="button" class="icon small" :disabled="page === 0" @click="page--">
            <ChevronLeft class="sm" />
          </button>
          {{ page + 1 }} / {{ Math.max(1, Math.ceil(sample.length / 50)) }}
          <button type="button" class="icon small" :disabled="(page + 1) * 50 >= sample.length" @click="page++">
            <ChevronRight class="sm" />
          </button>
        </div>
      </template>

      <!-- Native 400px Right Floating Sample Inspector (Replaces Legacy Modal) -->
      <Teleport
        v-if="workspace === 'benchmark' && studioLayout.benchmarkDetailOpen && detail.length"
        to="#studio-right-panel"
      >
        <RunDetail
          ref="detailRef"
          inline
          :rows="detail"
          :plan="job.plan"
          @close="closeDetail"
          @reproduce="openReproduceSample"
        />
      </Teleport>

      <!-- Overwrite-Guarded Load-to-Lab Dialog -->
      <LoadToLabDialog v-model:open="loadDialogOpen" :source="loadSource" />
    </template>

    <!-- ======================================================================
         STANDALONE MODE (100% Preserved for Standalone Astra Browser Regression)
         ====================================================================== -->
    <template v-else>
      <div v-if="tab === 1" class="run-bar">
        <div class="row">
          <h2>任务队列　{{ progress.toFixed(1) }}%</h2>
          <small>
            {{ job.done }} 已结算　{{ queue.length - job.done }} 未完成　并发 {{ job.plan.parallel }}
          </small>
          <div class="grow" />
          <span>¥{{ job.spent.toFixed(4) }} / {{ job.plan.budget }}</span>
          <label class="row" v-if="!active && job.state !== '已完成'">
            新预算
            <input type="number" step=".1" v-model.number="budget" />
          </label>
          <button class="outline" v-if="active" @click="control('已暂停')">
            <Pause />
            暂停
          </button>
          <button
            class="outline"
            v-else-if="job.state !== '已完成'"
            :disabled="!budget || budget < job.spent"
            @click="control('运行中')"
          >
            <Play />
            {{ job.state === '已暂停' ? '继续' : '断点续接' }}
          </button>
          <button v-if="locked" @click="control('已取消')">
            <Square />
            取消
          </button>
        </div>
        <div class="progress"><i :style="{ width: progress + '%' }" /></div>
      </div>
      <div class="filters row">
        <button
          v-for="(g, i) in job.plan.groups"
          :key="i"
          :class="{ off: !groups.includes(i) }"
          :title="[g.graph, g.prompt, 'T ' + g.temperature, 'Top P ' + g.topP].join(' · ')"
          @mouseenter="highlight = i"
          @mouseleave="highlight = undefined"
          @click="toggle(i)"
        >
          <span class="swatch" :style="{ background: colors[i] }"><Check v-if="groups.includes(i)" /></span>
          <b>{{ 'ABCD'[i] }}</b>
          {{ g.model }}
        </button>
        <div class="grow" />
        <Filter class="sm" />
        <select aria-label="场景" v-model="scene">
          <option value="">全部场景</option>
          <option v-for="s in scenes" :key="s">{{ s }}</option>
        </select>
        <select v-if="!tab" aria-label="分析指标" v-model="metric">
          <option v-for="m in metrics" :key="m" :value="m">{{ labels[m] }}</option>
        </select>
        <template v-else>
          <select v-model="status" aria-label="状态">
            <option value="">全部状态</option>
            <option v-for="s in statuses" :key="s">{{ s }}</option>
          </select>
          <input placeholder="搜索编号、输入或回复" v-model="query" />
        </template>
      </div>
      <div v-if="!tab" class="analysis">
        <div
          class="charts"
          :data-highlight="highlight !== undefined && groups.includes(highlight) ? highlight : undefined"
        >
          <Chart
            v-for="kind in ['line', 'bars', 'hist', 'scatter'] as const"
            :key="kind"
            v-bind="{ kind, groups, metric, colors }"
            :rows="filtered"
            @inspect="inspect"
            @highlight="highlight = $event"
          />
        </div>
        <div class="stats-title row">
          <h3>统计摘要</h3>
          <span>{{ labels[metric] }} · {{ unitOf(metric) }}</span>
          <div class="grow" />
          <small>均值 95% CI 按用例聚类重采样，少于 4 例不展示</small>
        </div>
        <div class="table-area">
          <table>
            <thead>
              <tr>
                <th>实验组</th>
                <th>成功 / 总数</th>
                <th>均值</th>
                <th>标准差</th>
                <th>p50</th>
                <th>p95</th>
                <th>均值 95% CI</th>
                <th>成功率</th>
                <th>缓存命中</th>
                <th>总成本</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="s in totals"
                :key="s.i"
                :class="{ lit: highlight === s.i }"
                @mouseenter="highlight = s.i"
                @mouseleave="highlight = undefined"
                @click="inspect(filtered.filter((t) => t.group === s.i))"
              >
                <td>
                  <b class="group-letter" :style="{ '--series': colors[s.i] }">{{ 'ABCD'[s.i] }}</b>
                  　{{ job.plan.groups[s.i].model }}
                </td>
                <td>{{ s.n }} / {{ s.count }}</td>
                <td>
                  <strong>{{ fmt(s.avg, metric) }}</strong>
                </td>
                <td>{{ fmt(s.sd, metric) }}</td>
                <td>{{ fmt(s.p50, metric) }}</td>
                <td>{{ fmt(s.p95, metric) }}</td>
                <td>
                  {{ Number.isFinite(s.lower) ? fmt(s.lower, metric) + ' – ' + fmt(s.upper, metric) : '—' }}
                </td>
                <td>{{ s.count ? s.rate.toFixed(1) + '%' : '—' }}</td>
                <td>{{ s.count ? s.hit.toFixed(1) + '%' : '—' }}</td>
                <td>¥{{ s.cost.toFixed(4) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <template v-else>
        <div class="table-area runs">
          <table>
            <thead>
              <tr>
                <th>运行 ID</th>
                <th>组</th>
                <th>场景</th>
                <th>轮 / 重复</th>
                <th>输入</th>
                <th>状态</th>
                <th>综合质量</th>
                <th>输入 / 输出</th>
                <th>缓存命中</th>
                <th>TTFT</th>
                <th>端到端</th>
                <th>tok/s</th>
                <th>成本</th>
                <th />
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in byPage" :key="r.id" @click="inspect([r])">
                <td>{{ r.id }}</td>
                <td :style="{ color: colors[r.group] }">
                  <b>{{ 'ABCD'[r.group] }}</b>
                </td>
                <td>{{ r.scene }}</td>
                <td>{{ r.turn }} / {{ r.rep }}</td>
                <td class="sample-text">{{ r.input }}</td>
                <td :class="r.error ? 'bad' : 'accent'">{{ r.status }}</td>
                <td>{{ r.error ? '—' : fmt(r.quality) }}</td>
                <td>{{ r.inputTokens }} / {{ r.outputTokens }}</td>
                <td>{{ ((100 * r.cached) / r.inputTokens).toFixed(1) }}%</td>
                <td>{{ r.ttft ? r.ttft + ' ms' : '—' }}</td>
                <td>{{ r.latency }} ms</td>
                <td>{{ r.speed ? r.speed.toFixed(1) : '—' }}</td>
                <td>¥{{ fmt(r.cost, 'cost') }}</td>
                <td><ChevronRight class="sm" /></td>
              </tr>
            </tbody>
          </table>
          <p v-if="!byPage.length">没有符合条件的已结算记录</p>
        </div>
        <div class="row paging">
          <button
            v-for="s in statuses"
            :key="s"
            :class="{ on: status === s }"
            @click="status = status === s ? '' : s"
          >
            {{ s }}　{{ filtered.filter((r) => r.status === s).length }}
          </button>
          <div class="grow" />
          共 {{ sample.length }} 条
          <button class="icon" :disabled="page === 0" @click="page--"><ChevronLeft /></button>
          {{ page + 1 }} / {{ Math.max(1, Math.ceil(sample.length / 50)) }}
          <button class="icon" :disabled="(page + 1) * 50 >= sample.length" @click="page++">
            <ChevronRight />
          </button>
        </div>
      </template>
      <footer>
        <span>当前实验组与场景　{{ successCount }} / {{ filtered.length }} 成功</span>
        <span>{{ tokens.toLocaleString() }} tokens</span>
        <span>¥{{ sum(filtered, 'cost').toFixed(4) }}</span>
        <div class="grow" />
        <span v-if="!tab">图表与分位数仅含成功样本，合计费用含全部尝试　·　点击图形查看样本</span>
        <span v-else>本地断点按已结算记录保存</span>
      </footer>
      <RunDetail v-if="detail.length" :rows="detail" :plan="job.plan" @close="closeDetail" />
    </template>
  </div>
</template>
