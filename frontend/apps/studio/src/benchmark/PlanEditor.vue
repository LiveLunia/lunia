<script setup lang="ts">
import { computed } from 'vue'
import { Plus, Trash2, FlaskConical, Play } from 'lucide-vue-next'
import { caseCount, datasets, turns, simulate } from '../mocks/benchmark'
import { sum, tick, type Plan, type Job } from '../domain/benchmark'
import { graphNames, models, prompts, clone, studioEmbedded } from '../stores/studio'
import { variants } from '../stores/experiment'
const plan = defineModel<Plan>({ required: true })
const props = defineProps<{ locked: boolean }>()
defineEmits(['start'])
const count = computed(
  () => caseCount(plan.value.dataset) * turns * plan.value.repeats * plan.value.groups.length,
)
const valid = computed(
  () =>
    Number.isInteger(plan.value.repeats) &&
    plan.value.repeats >= 1 &&
    plan.value.repeats <= 12 &&
    Number.isInteger(plan.value.parallel) &&
    plan.value.parallel >= 1 &&
    plan.value.parallel <= 32 &&
    plan.value.budget > 0 &&
    plan.value.groups.every(
      (g) =>
        typeof g.temperature === 'number' &&
        g.temperature >= 0 &&
        g.temperature <= 2 &&
        typeof g.topP === 'number' &&
        g.topP >= 0 &&
        g.topP <= 1,
    ),
)
const forecast = computed(() => {
  if (!valid.value) return { cost: 0, n: 0 }
  const rows = simulate(plan.value)
  const run: Job = { plan: plan.value, state: '运行中', spent: 0, done: 0 }
  while (run.state === '运行中') tick(run, rows)
  return { cost: sum(rows, 'cost'), n: run.done }
})
function loadLab() {
  plan.value.groups = variants.value.map((v, i) => ({
    model: v.model,
    temperature: v.temperature,
    topP: v.topP,
    parts: clone(v.parts),
    graph: graphNames[0],
    prompt: 'Lab ' + (i ? 'B' : 'A'),
  }))
}
</script>
<template>
  <div class="plans" :class="{ embedded: studioEmbedded }">
    <h2>实验配置</h2>
    <div class="config">
      <label>
        测试集
        <select v-model="plan.dataset">
          <option v-for="name in datasets" :key="name">{{ name }}</option>
        </select>
      </label>
      <label>
        每例重复次数
        <input type="number" v-model.number="plan.repeats" min="1" max="12" />
      </label>
      <label>
        最大并发
        <input type="number" v-model.number="plan.parallel" min="1" max="32" />
      </label>
      <label>
        预算上限（¥）
        <input v-model.number="plan.budget" type="number" min=".001" step=".1" />
      </label>
    </div>
    <div class="row">
      <h2>对照方案</h2>
      <div class="grow" />
      <button type="button" @click="loadLab">
        <FlaskConical class="sm" />
        载入 Lab A / B
      </button>
      <button
        type="button"
        class="outline"
        :disabled="plan.groups.length >= 4"
        @click="plan.groups.push(clone(plan.groups.at(-1)!))"
      >
        <Plus class="sm" />
        复制一组
      </button>
    </div>
    <div class="plans-table-wrap">
      <table>
        <thead>
          <tr>
            <th>实验组</th>
            <th>模型</th>
            <th>Graph</th>
            <th>提示词版本</th>
            <th>Temperature</th>
            <th>Top P</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="(g, i) in plan.groups" :key="i">
            <td>{{ 'ABCD'[i] }}</td>
            <td>
              <select v-model="g.model">
                <option v-for="m in models" :key="m">{{ m }}</option>
              </select>
            </td>
            <td>
              <select v-model="g.graph">
                <option v-for="n in graphNames.filter((_, index) => index !== 4)" :key="n">{{ n }}</option>
              </select>
            </td>
            <td>
              <select v-model="g.prompt" @change="g.parts = undefined">
                <option v-if="g.parts">{{ g.prompt }}</option>
                <option v-for="p in prompts" :key="p">{{ p }}</option>
              </select>
            </td>
            <td><input type="number" min="0" max="2" step=".05" v-model.number="g.temperature" /></td>
            <td><input type="number" min="0" max="1" step=".05" v-model.number="g.topP" /></td>
            <td>
              <button
                type="button"
                class="icon"
                :disabled="plan.groups.length < 2"
                @click="plan.groups.splice(i, 1)"
              >
                <Trash2 class="sm" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="muted">同一用例在 {{ turns }} 个对话深度分别取样，各组交错派发。每个深度复用同一条探测问题。</p>
    <div class="row summary">
      <strong v-if="valid">{{ count.toLocaleString() }} 次调用　预计 ¥{{ forecast.cost.toFixed(4) }}</strong>
      <span class="bad" v-else>请检查次数（1–12）、并发（1–32）、预算和采样参数</span>
      <span class="amber" v-if="valid && forecast.n < count">预计在第 {{ forecast.n }} 次后触及预算</span>
      <div class="grow" />
      <small v-if="props.locked">请先完成或取消正在执行的任务</small>
      <button type="button" class="primary" @click="$emit('start')" :disabled="props.locked || !valid">
        <Play class="sm" />
        开始批量实验
      </button>
    </div>
  </div>
</template>
<style scoped>
.plans {
  max-width: 1500px;
  margin: auto;
  padding: 5vh 4vw;
  width: 100%;
  overflow: auto;
}
.plans.embedded {
  max-width: none;
  margin: 0;
  padding: 22px 24px 26px;
  flex: 1;
  min-height: 0;
}
.config {
  display: grid;
  grid-template-columns: 2fr 1fr 1fr 1fr;
  gap: 20px;
  margin: 18px 0 36px;
}
.plans.embedded .config {
  grid-template-columns: 1.8fr 1fr 1fr 1fr;
  gap: 14px;
  margin: 14px 0 28px;
}
.config label {
  display: grid;
  gap: 8px;
  font-size: 13px;
  color: var(--muted);
}
.plans-table-wrap {
  overflow-x: auto;
}
.plans table {
  margin: 16px 0;
  border-block: 1px solid var(--line);
}
.plans td {
  height: 58px;
  padding: 8px 10px;
}
.plans th {
  text-align: left;
  padding: 0 10px;
}
.plans td input {
  width: 80px;
}
.plans select,
.plans input {
  height: 34px;
  width: 100%;
}
.summary {
  margin-top: 28px;
  padding-top: 18px;
  border-top: 1px solid var(--line);
}
</style>
