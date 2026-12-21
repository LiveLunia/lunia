<script setup lang="ts">
import { ref, onUnmounted, computed } from 'vue'
import { ListStart, Play } from 'lucide-vue-next'
import { type Task, dispatch, release, type DispatchPlan } from '../domain/scheduler'
import { notify } from '../stores/studio'
const props = defineProps<{
  live: DispatchPlan
  draft: DispatchPlan
  event: string
  message: string
  tasks: Task[]
}>()
const clock = ref(Date.now())
const timer = window.setInterval(() => {
  clock.value = Date.now()
  release(props.tasks, props.live.parallel, clock.value)
}, 160)
onUnmounted(() => clearInterval(timer))
const list = computed(() => [...props.tasks].reverse())
function send() {
  const count = props.tasks.length
  dispatch(props.tasks, props.live, props.event, props.message, Date.now())
  if (count === props.tasks.length) notify('当前运行版没有匹配的订阅')
}
</script>
<template>
  <section class="dispatch">
    <div class="row">
      <ListStart />
      <h3>调度模拟</h3>
      <span class="divider" />
      草稿并发
      <select v-model.number="draft.parallel">
        <option v-for="n in [1, 2, 4, 8]" :key="n">{{ n }}</option>
      </select>
      重叠任务
      <select v-model="draft.overlap">
        <option>排队</option>
        <option>抢占</option>
        <option>丢弃</option>
      </select>
      <div class="grow" />
      <small>运行 v{{ live.version }}　并发 {{ live.parallel }} · {{ live.overlap }}</small>
      <button class="outline" @click="send">
        <Play />
        派发测试事件
      </button>
    </div>
    <div v-if="tasks.length" class="task-list">
      <div v-for="t in list" :key="t.id" class="row">
        <small>#{{ t.id }}　v{{ t.version }}</small>
        <strong>{{ t.name }}</strong>
        {{ t.event }}
        <div class="grow" />
        <small v-if="t.status === '运行中'">{{ (Math.max(0, t.until - clock) / 1000).toFixed(1) }} s</small>
        <span :class="t.status === '运行中' ? 'accent' : 'muted'">{{ t.status }}</span>
      </div>
    </div>
  </section>
</template>
<style scoped>
.dispatch {
  padding: 15px 23px;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}
.task-list {
  max-height: 108px;
  overflow: auto;
  margin-top: 10px;
}
.task-list > div {
  gap: 16px;
  min-height: 34px;
  border-top: 1px solid var(--line);
}
</style>
