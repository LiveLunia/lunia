<script setup lang="ts">
import { ref } from 'vue'
import { EyeOff, ArrowRight, Check } from 'lucide-vue-next'
import { variants } from '../stores/experiment'
import { labInput, restore, stash, clone } from '../stores/studio'
import { reply } from '../mocks/lab'
const scenarios = ['外面下雨了，你有带伞吗？', '明天的面试有点紧张。', '我把伞带回来了，猜猜在哪儿找到的？']
const votes = ref(
  restore<{ input: string; choice: string; reason: string; order: number[]; models: string[] }[]>(
    'votes',
    [],
  ),
)
const input = ref(labInput.value),
  reason = ref(''),
  choice = ref('')
const order = ref<number[]>([])
const answers = ref<ReturnType<typeof reply>[]>([])
function next(first = false) {
  if (!first) input.value = scenarios[votes.value.length % scenarios.length]
  choice.value = ''
  reason.value = ''
  order.value = Math.random() < 0.5 ? [1, 0] : [0, 1]
  answers.value = order.value.map((i) => reply(variants.value[i], input.value, votes.value.length))
}
next(true)
function vote(v: string) {
  if (choice.value) return
  choice.value = v
  votes.value.push({
    input: input.value,
    choice: v,
    reason: reason.value,
    order: clone(order.value),
    models: variants.value.map((v) => v.model),
  })
  stash('votes', votes.value)
}
</script>
<template>
  <div class="blind">
    <section>
      <h2 class="row">
        <EyeOff />
        匿名偏好测试
      </h2>
      <p class="muted">候选顺序已随机打乱，提交选择后揭示方案。已记录 {{ votes.length }} 票。</p>
      <article>{{ input }}</article>
      <div class="pair">
        <div v-for="(a, i) in answers" :key="i">
          <h2>回答 {{ i ? 'B' : 'A' }}</h2>
          <p>{{ a.text }}</p>
          <small v-if="choice">
            方案 {{ order[i] ? 'B' : 'A' }}　{{ variants[order[i]].model }}　{{ a.output }} tokens
          </small>
          <button
            :disabled="!!choice"
            class="outline"
            :class="{ on: choice === (i ? 'B' : 'A') }"
            @click="vote(i ? 'B' : 'A')"
          >
            <Check />
            更喜欢 {{ i ? 'B' : 'A' }}
          </button>
        </div>
      </div>
      <div class="row">
        <input class="grow" v-model="reason" :disabled="!!choice" placeholder="判断依据（选填）" />
        <button class="outline" :disabled="!!choice" @click="vote('平局')">难分高下</button>
        <button class="primary" :disabled="!choice" @click="next()">
          下一组
          <ArrowRight />
        </button>
      </div>
      <p v-if="choice" class="accent">已记录选择　{{ choice }}</p>
    </section>
  </div>
</template>
<style scoped>
.blind {
  overflow: auto;
  padding: 6vh 5vw;
  height: 100%;
}
section {
  max-width: 1180px;
  margin: auto;
  font-size: 16px;
}
p {
  margin: 14px 0;
  line-height: 1.9;
}
.pair {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  border-block: 1px solid var(--line);
  margin: 24px 0;
  background: var(--panel);
}
.pair div {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  padding: 36px;
  gap: 16px;
}
.pair div + div {
  border-left: 1px solid var(--line);
}
.pair p {
  flex: 1;
}
article {
  margin-top: 44px;
  padding: 20px 24px;
  background: var(--active);
  color: var(--accent);
}
</style>
