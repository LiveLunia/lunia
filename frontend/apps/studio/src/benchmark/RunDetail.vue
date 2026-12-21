<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { X, ChevronLeft, ChevronRight, FlaskConical } from 'lucide-vue-next'
import { dimensions, labels, fmt, type Trial, type Plan } from '../domain/benchmark'

const props = defineProps<{
  rows: Trial[]
  plan: Plan
  inline?: boolean
}>()

const emit = defineEmits<{
  close: []
  reproduce: [trial: Trial]
}>()

const index = ref(0)

watch(
  () => props.rows,
  () => {
    index.value = 0
  },
)

const r = computed(() => props.rows[index.value] ?? props.rows[0])
const scheme = computed(() => (r.value ? props.plan.groups[r.value.group] : undefined))

function step(delta: number) {
  const next = index.value + delta
  if (next >= 0 && next < props.rows.length) {
    index.value = next
  }
}

defineExpose({ step })
</script>

<template>
  <!-- EMBEDDED NATIVE 400px FLOATING SAMPLE INSPECTOR (Flat Hairlines, Zero Nested Cards) -->
  <div v-if="inline && r && scheme" class="b2-detail-pane">
    <header class="b2-detail-head">
      <h2>样本 {{ r.id }}</h2>
      <div class="grow" />
      <div class="b2-stepper">
        <button
          type="button"
          class="icon small"
          title="上一个样本 (←)"
          aria-label="上一个样本"
          :disabled="index === 0"
          @click="step(-1)"
        >
          <ChevronLeft class="sm" />
        </button>
        <span>{{ index + 1 }} / {{ rows.length }}</span>
        <button
          type="button"
          class="icon small"
          title="下一个样本 (→)"
          aria-label="下一个样本"
          :disabled="index >= rows.length - 1"
          @click="step(1)"
        >
          <ChevronRight class="sm" />
        </button>
      </div>
      <button
        type="button"
        class="icon small"
        title="收起样本详情"
        aria-label="收起样本详情"
        @click="emit('close')"
      >
        <X class="sm" />
      </button>
    </header>

    <div class="b2-detail-scroll">
      <section class="b2-d-sec">
        <div class="b2-d-title">
          <strong>{{ 'ABCD'[r.group] }} 组 · {{ scheme.model }}</strong>
          <span :class="r.error ? 'bad' : 'accent'">{{ r.status }}</span>
        </div>
        <p class="b2-d-meta">{{ scheme.graph }} / {{ scheme.prompt }}</p>
        <p class="b2-d-meta">
          T {{ scheme.temperature }} · Top P {{ scheme.topP }} · 用例 {{ r.caseId + 1 }}（{{ r.scene }} · 第
          {{ r.turn }} 轮 · 第 {{ r.rep }} 次）
        </p>
      </section>

      <section class="b2-d-sec">
        <div class="b2-d-label">
          <span>输入</span>
          <small>{{ r.inputTokens }} tokens（含历史）</small>
        </div>
        <p class="b2-d-prose">{{ r.input }}</p>

        <div class="b2-d-label">
          <span>输出</span>
          <small>{{ r.outputTokens }} tokens</small>
        </div>
        <p v-if="r.output" class="b2-d-prose">{{ r.output }}</p>
        <p v-if="r.error" class="b2-d-prose bad">{{ r.error }}</p>
      </section>

      <section v-if="!r.error" class="b2-d-sec">
        <div class="b2-d-label">
          <span>四维评分</span>
          <strong class="accent">综合质量 {{ fmt(r.quality) }}</strong>
        </div>
        <div class="b2-scores">
          <div v-for="k in dimensions" :key="k" class="b2-score-row">
            <span>{{ labels[k] }}</span>
            <div class="b2-bar"><i :style="{ width: Math.min(100, Math.max(0, r[k])) + '%' }" /></div>
            <output>{{ fmt(r[k]) }}</output>
          </div>
        </div>
      </section>

      <section class="b2-d-sec">
        <div class="b2-d-label">
          <span>性能与成本</span>
          <small>模拟实验数据</small>
        </div>
        <div class="b2-kv-grid">
          <div>
            <small>TTFT</small>
            <span>{{ r.ttft ? r.ttft + ' ms' : '—' }}</span>
          </div>
          <div>
            <small>端到端</small>
            <span>{{ r.latency }} ms</span>
          </div>
          <div>
            <small>生成速度</small>
            <span>{{ r.speed ? r.speed.toFixed(1) + ' tok/s' : '—' }}</span>
          </div>
          <div>
            <small>前缀缓存</small>
            <span>{{ r.cached }} / {{ r.inputTokens }}</span>
          </div>
          <div>
            <small>单次成本</small>
            <span>¥{{ fmt(r.cost, 'cost') }}</span>
          </div>
        </div>
      </section>

      <section class="b2-d-sec">
        <details class="b2-snapshot">
          <summary>提示词快照 · {{ scheme.prompt }}</summary>
          <div v-if="scheme.parts?.length" class="b2-snap-list">
            <div v-for="p in scheme.parts.filter((p) => p.active)" :key="p.id" class="b2-snap-item">
              <small>{{ p.depth }} · {{ p.name }}</small>
              <p>{{ p.body }}</p>
            </div>
          </div>
          <p v-else class="b2-d-meta">
            使用基线提示词版本「{{ scheme.prompt }}」与工作流「{{ scheme.graph }}」（无自定义 Lab 覆写片段）。
          </p>
        </details>
      </section>
    </div>

    <footer class="b2-detail-foot">
      <button type="button" class="primary b2-repro-btn" @click="emit('reproduce', r)">
        <FlaskConical class="sm" />
        载入 Lab 复现
      </button>
    </footer>
  </div>

  <!-- STANDALONE MODAL DRAWER (Preserved for standalone apps/studio regression tests) -->
  <div v-else-if="r && scheme" class="overlay" @mousedown.self="emit('close')">
    <aside class="dialog detail">
      <header>
        <h2>实验样本　{{ r.id }}</h2>
        <div class="grow" />
        <button class="icon" title="上一个" :disabled="!index" @click="index--"><ChevronLeft /></button>
        <span>{{ index + 1 }} / {{ rows.length }}</span>
        <button class="icon" title="下一个" :disabled="index === rows.length - 1" @click="index++">
          <ChevronRight />
        </button>
        <button class="icon" @click="emit('close')"><X /></button>
      </header>
      <div class="info">
        <strong>{{ 'ABCD'[r.group] }} 组　{{ scheme.model }}</strong>
        <span>{{ scheme.graph }}　/　{{ scheme.prompt }}</span>
        <span>Temperature {{ scheme.temperature }}　·　Top P {{ scheme.topP }}</span>
        <span>用例 {{ r.caseId + 1 }}　{{ r.scene }}　/　第 {{ r.turn }} 轮　/　第 {{ r.rep }} 次重复</span>
        <details v-if="scheme.parts">
          <summary>Lab 注入快照</summary>
          <p v-for="p in scheme.parts.filter((p) => p.active)" :key="p.id">{{ p.depth }} · {{ p.body }}</p>
        </details>
        <h3>
          输入　
          <small>chat.message · {{ r.inputTokens }} tokens，含历史</small>
        </h3>
        <p>{{ r.input }}</p>
        <h3>
          输出　
          <small>{{ r.status }} · {{ r.outputTokens }} tokens</small>
        </h3>
        <p v-if="r.output">{{ r.output }}</p>
        <p class="bad" v-if="r.error">{{ r.error }}</p>
        <template v-if="!r.error">
          <h3>综合质量　{{ fmt(r.quality) }}</h3>
          <div class="score" v-for="k in dimensions" :key="k">
            <span>{{ labels[k] }}</span>
            <meter min="0" max="100" :value="r[k]" />
            {{ fmt(r[k]) }}
          </div>
        </template>
        <h3>运行指标</h3>
        <div class="row">
          TTFT {{ r.ttft || '—' }} ms　端到端 {{ r.latency }} ms　生成
          {{ r.speed ? r.speed.toFixed(1) : '—' }} tok/s
        </div>
        <div>缓存 {{ r.cached }} / {{ r.inputTokens }} tokens　成本 ¥{{ fmt(r.cost, 'cost') }}</div>
        <small>模拟实验数据　·　输入仅展示当前探测消息</small>
      </div>
    </aside>
  </div>
</template>

<style scoped>
/* Standalone modal styles */
.overlay {
  justify-items: end;
}
.detail {
  height: 100%;
  max-height: 100%;
  border-radius: 0;
  width: 580px;
}
.info {
  display: grid;
  gap: 14px;
  padding: 28px;
  color: var(--text);
}
.info h3 {
  margin-top: 12px;
  color: var(--ink);
}
.info p {
  background: var(--field);
  padding: 18px;
  line-height: 1.75;
  border-radius: 6px;
  overflow-wrap: anywhere;
}
.score {
  display: grid;
  grid-template-columns: 110px 1fr 45px;
  gap: 16px;
  align-items: center;
}
meter {
  width: 100%;
}
meter::-webkit-meter-optimum-value {
  background: var(--focus);
}

/* Embedded 400px Floating Sample Inspector (Flat Hairlines, Zero Nested Sub-Cards) */
.b2-detail-pane {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--panel);
}

.b2-detail-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--line);
  flex: none;
}

.b2-detail-head h2 {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  font-family: var(--font-mono);
}

.b2-stepper {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.b2-detail-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 4px 16px 16px;
}

.b2-d-sec {
  padding: 14px 0;
  border-bottom: 1px solid var(--line);
  display: grid;
  gap: 8px;
}

.b2-d-sec:last-child {
  border-bottom: 0;
}

.b2-d-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13.5px;
  color: var(--ink);
}

.b2-d-meta {
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}

.b2-d-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--ink);
}

.b2-d-label small {
  font-weight: 400;
  color: var(--muted);
}

.b2-d-prose {
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--ink);
  padding: 10px 12px;
  border-radius: var(--radius-sm, 8px);
  background: var(--field);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.b2-scores {
  display: grid;
  gap: 8px;
}

.b2-score-row {
  display: grid;
  grid-template-columns: 78px 1fr 44px;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
  color: var(--text);
}

.b2-score-row output {
  text-align: right;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
}

.b2-bar {
  height: 6px;
  border-radius: 3px;
  background: var(--field);
  overflow: hidden;
}

.b2-bar i {
  display: block;
  height: 100%;
  border-radius: 3px;
  background: var(--focus);
}

.b2-kv-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 12px;
}

.b2-kv-grid div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  font-size: 12.5px;
}

.b2-kv-grid small {
  color: var(--muted);
  font-size: 12px;
}

.b2-kv-grid span {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
}

.b2-snapshot summary {
  cursor: pointer;
  font-size: 12.5px;
  color: var(--ink);
  font-weight: 500;
}

.b2-snap-list {
  display: grid;
  gap: 8px;
  margin-top: 8px;
}

.b2-snap-item small {
  display: block;
  font-size: 11.5px;
  color: var(--muted);
  margin-bottom: 2px;
}

.b2-snap-item p {
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--text);
}

.b2-detail-foot {
  padding: 12px 16px;
  border-top: 1px solid var(--line);
  background: var(--panel);
  flex: none;
}

.b2-repro-btn {
  width: 100%;
  height: 36px;
  justify-content: center;
}
</style>
