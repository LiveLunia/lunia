<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  Blocks,
  X,
  RefreshCw,
  RotateCcw,
  Plus,
  Trash2,
  ArrowDown,
  ArrowUp,
  Download,
  TriangleAlert,
} from 'lucide-vue-next'
import { arbitrate, events, policies, type Rule } from '../domain/routing'
import type { Graph } from '../domain/graph'
import SchedulePanel from './SchedulePanel.vue'
import { reload, type Task, type DispatchPlan } from '../domain/scheduler'
import { schema } from '../domain/graphFile'
import { valid } from '../domain/edits'
import { clone, graphId, graphNames, notify, restore, stash } from '../stores/studio'
import { examples } from '../mocks/graphs'
const props = defineProps<{ graph: Graph }>()
defineEmits(['close'])
type Deployment = DispatchPlan & { graphs: Record<number, Graph> }
const tasks = ref<Task[]>([])
const rule = (
  name: string,
  event: string,
  priority: number,
  policy: Rule['policy'],
  pattern = '',
  source?: number,
): Rule => ({ name, event, priority, policy, pattern, source, enabled: true })
const live = ref(
  restore<Deployment>('active', {
    version: 1,
    parallel: 1,
    overlap: '排队',
    graphs: { 0: examples[0](), 2: examples[2]() },
    mode: '排空旧任务',
    rules: [
      rule('群聊命令路由', events[0], 100, '独占', '^/status', 2),
      rule('傲娇生成器', events[0], 60, '独占', '', 0),
      rule('自定义回戳', events[1], 30, '并行'),
      rule('Actor 默认回戳', events[1], 10, '并行'),
      rule('Actor 默认回复', events[0], 0, '兜底'),
    ],
  }),
)
const previous = ref(restore<Deployment | null>('previous', null))
const draft = ref(restore('rules', clone(live.value)))
const event = ref('chat.poke'),
  message = ref('你在吗？'),
  checkLive = ref(false)
const sim = computed(() =>
  arbitrate((checkLive.value ? live : draft).value.rules, event.value, message.value),
)
const diagnostics = computed(() => arbitrate(draft.value.rules, event.value, message.value))
function register() {
  const id = graphId.value
  draft.value.graphs[id] = clone(props.graph)
  const entry = props.graph.nodes.find((n) => n.data.kind === 'ChatEvent')
  const regex = props.graph.nodes.find((n) => n.data.kind === 'Regex')
  const policy = props.graph.nodes.find((n) => n.data.kind === 'Policy')
  const type = String(entry?.data.params['订阅'] ?? (id === 1 ? 'sticker.select' : 'custom'))
  const old = draft.value.rules.find((r) => r.source === id)
  const value = rule(
    graphNames[id],
    type,
    Number(policy?.data.params['优先级'] ?? old?.priority ?? 50),
    (policy?.data.params['策略'] ?? old?.policy ?? '独占') as Rule['policy'],
    String(regex?.data.params['模式'] ?? old?.pattern ?? ''),
    id,
  )
  if (old) Object.assign(old, value)
  else draft.value.rules.push(value)
  if (stash('rules', draft.value)) notify('已保存插件快照 · 热重载后生效')
}
function move(i: number, step: number) {
  const list = draft.value.rules.sort((a, b) => b.priority - a.priority)
  const j = i + step
  ;[list[i], list[j]] = [list[j], list[i]]
  list.forEach((r, index) => (r.priority = (list.length - index) * 10))
}
function activate(next: Deployment) {
  const problem = Object.values(next.graphs).some((g) => !g.nodes.length || g.edges.some((e) => !valid(g, e)))
  if (problem || arbitrate(next.rules, event.value, message.value).errors.length) {
    notify('校验失败，继续使用原运行版本')
    return
  }
  const old = clone(live.value),
    snapshot = clone(next)
  snapshot.version = old.version + 1
  if (!stash('previous', old) || !stash('active', snapshot)) return
  reload(tasks.value, snapshot, Date.now())
  previous.value = old
  live.value = snapshot
  draft.value = clone(snapshot)
  stash('rules', draft.value)
  checkLive.value = true
  notify('模拟热重载完成 · 新事件使用 v' + snapshot.version)
}
function download() {
  const a = document.createElement('a')
  const url = URL.createObjectURL(
    new Blob([JSON.stringify({ schema, name: graphNames[graphId.value], graph: props.graph }, null, 2)], {
      type: 'application/json',
    }),
  )
  a.href = url
  a.download = graphNames[graphId.value] + '.lunia.json'
  a.click()
  URL.revokeObjectURL(url)
}
</script>
<template>
  <div class="overlay" @mousedown.self="$emit('close')">
    <section class="dialog plugins" role="dialog" aria-label="插件管理">
      <header>
        <Blocks />
        <h2>插件与事件调度</h2>
        <small>本地模拟　运行版本 v{{ live.version }}</small>
        <button class="icon" @click="$emit('close')"><X /></button>
      </header>
      <div class="row bar">
        <strong>{{ graphNames[graphId] }}</strong>
        <small>{{ graph.nodes.length }} 个节点</small>
        <div class="grow" />
        <button class="outline" @click="download">
          <Download />
          导出 Graph
        </button>
        <button class="outline" @click="register">
          <Plus />
          保存为插件
        </button>
      </div>
      <div class="rules">
        <div class="rule muted">
          <span>启用</span>
          <span>工作流</span>
          <span>订阅</span>
          <span>过滤正则</span>
          <span>策略</span>
          <span>优先级</span>
          <span>排序</span>
        </div>
        <div v-for="(r, i) in draft.rules" :key="r.name" class="rule">
          <input type="checkbox" v-model="r.enabled" />
          <strong>{{ r.name }}</strong>
          <select v-model="r.event">
            <option v-for="v in events" :key="v">{{ v }}</option>
          </select>
          <input v-model="r.pattern" placeholder="全部" />
          <select v-model="r.policy">
            <option v-for="v in policies" :key="v">{{ v }}</option>
          </select>
          <input v-model.number="r.priority" type="number" />
          <div class="row">
            <button class="icon" @click="move(i, -1)" :disabled="!i"><ArrowUp /></button>
            <button class="icon" @click="move(i, 1)" :disabled="i === draft.rules.length - 1">
              <ArrowDown />
            </button>
            <button
              v-if="r.source !== undefined"
              class="icon bad"
              @click="
                () => {
                  draft.rules.splice(i, 1)
                  if (r.source !== undefined) delete draft.graphs[r.source]
                }
              "
            >
              <Trash2 />
            </button>
          </div>
        </div>
      </div>
      <div class="diagnosis">
        <div class="row">
          <h3>仲裁预演</h3>
          <select v-model="event">
            <option v-for="v in events" :key="v">{{ v }}</option>
          </select>
          <input class="grow" v-model="message" />
          <button :class="{ on: !checkLive }" @click="checkLive = false">草稿</button>
          <button :class="{ on: checkLive }" @click="checkLive = true">运行版本</button>
        </div>
        <div class="route">
          <span v-for="item in sim.routes.filter((v) => v.rule.event === event)" :key="item.rule.name">
            {{ item.rule.priority }}　{{ item.rule.name }}　
            <strong :class="item.status === '派发' ? 'accent' : 'muted'">{{ item.status }}</strong>
          </span>
        </div>
        <p v-for="issue in [...sim.conflicts, ...sim.errors]" :key="issue" class="amber row">
          <TriangleAlert />
          {{ issue }}
        </p>
        <p v-if="!sim.conflicts.length && !sim.errors.length" class="accent">当前样本只有一路输出。</p>
      </div>
      <SchedulePanel v-bind="{ live, draft, event, message, tasks }" />
      <div class="row bar">
        <select v-model="draft.mode">
          <option>排空旧任务</option>
          <option>取消旧任务</option>
        </select>
        <small>按优先级降序派发，旁听不产生输出</small>
        <div class="grow" />
        <button :disabled="!previous" @click="previous && activate(previous)">
          <RotateCcw />
          回退上一版
        </button>
        <button class="outline" @click="stash('rules', draft) && notify('调度草稿已保存')">保存草稿</button>
        <button class="primary" :disabled="!!diagnostics.errors.length" @click="activate(draft)">
          <RefreshCw />
          热重载
        </button>
      </div>
    </section>
  </div>
</template>
<style scoped>
.plugins {
  width: 1030px;
}
.bar {
  padding: 15px 22px;
}
.rules {
  padding: 0 22px 18px;
  overflow: auto;
}
.rule {
  display: grid;
  grid-template-columns: 36px 1.1fr 1fr 1fr 100px 76px 110px;
  align-items: center;
  gap: 12px;
  min-width: 850px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}
.rule .row {
  gap: 0;
}
.diagnosis {
  background: var(--bar);
  border-block: 1px solid var(--line);
  padding: 20px 24px;
  font-size: 13px;
}
.route {
  display: flex;
  flex-wrap: wrap;
  gap: 20px;
  margin: 20px 0;
}
.route span {
  padding: 8px 14px;
  border-left: 3px solid var(--stroke);
  background: var(--panel);
}
</style>
