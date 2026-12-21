<script setup lang="ts">
import { ref, computed, watch, onUnmounted } from 'vue'
import { useWorkspaceLifecycle } from '../composables/useLifecycle'
import { ScanFace, Brain, Radio, Play, RotateCcw, Pause, Clock3, X } from 'lucide-vue-next'
import { scenes } from '../mocks/actor'
import { models, studioEmbedded, workspace } from '../stores/studio'
import { studioLayout } from '../stores/layout'
import { variants } from '../stores/experiment'
const scenario = ref(0),
  ms = ref(1250),
  delay = ref(360),
  focus = ref('私聊 · 阿澈'),
  decision = ref(models[1]),
  receipt = ref('成功')
const quick = ref(false),
  active = ref(true),
  playing = ref(false)
const s = computed(() => scenes[scenario.value])
const revised = computed(() => ms.value >= delay.value + 320)
const silent = computed(() => !s.value.reply || !active.value)
const ack = computed(() => delay.value + 840)
const received = computed(() => ms.value >= ack.value && !silent.value && receipt.value === '成功')
const fastDelivered = computed(() => active.value && quick.value && ms.value >= 180 && delay.value > 180)
const trace = computed(
  () =>
    [
      [0, 'EventEnvelope', s.value.message],
      [
        90,
        '快反应 · ' + decision.value,
        active.value ? s.value.initial + '，候选「' + s.value.draft + '」' : '注意力不足，旁听',
      ],
      [
        180,
        '首次提交',
        !active.value || !quick.value
          ? '保留内部候选，等待复核'
          : delay.value > 180
            ? '已交付，加入后续上下文'
            : '收到补充事件，取消旧候选',
      ],
      [delay.value, scenario.value === 2 ? 'chat.recall' : 'chat.message', s.value.extra],
      [delay.value + 320, '慢理解 · ' + models[0], s.value.thought],
      [
        delay.value + 650,
        '行为决策 · ' + variants.value[0].model,
        silent.value ? '沉默，不提交' : s.value.reply,
      ],
      [
        ack.value,
        'ActionRouter',
        silent.value
          ? '没有出站动作'
          : receipt.value === '成功'
            ? '平台已确认，记录实际交付'
            : '平台拒绝，未写入出站经历',
      ],
    ] as [number, string, string][],
)
const ordered = computed(() => [...trace.value].sort((a, b) => a[0] - b[0]))
function play() {
  if (ms.value >= 2200) ms.value = 0
  playing.value = !playing.value
}
const repeat = window.setInterval(() => {
  if (playing.value) {
    ms.value = Math.min(ms.value + 20, 2200)
    if (ms.value >= 2200) playing.value = false
  }
}, 50)
watch(scenario, () => {
  ms.value = 0
  playing.value = true
})
onUnmounted(() => clearInterval(repeat))
useWorkspaceLifecycle(
  () => {},
  () => {
    playing.value = false
  },
)
</script>
<template>
  <!-- Embedded Centered L2 Layout: Controls + Dual-Path Timeline in Center, Actor Snapshot in Right Floating Panel -->
  <template v-if="studioEmbedded">
    <div class="l2-sub-main">
      <div class="actor-inline-bar">
        <label class="row">
          <Radio class="sm" />
          <select v-model.number="scenario" aria-label="场景">
            <option v-for="(item, i) in scenes" :value="i" :key="i">{{ item.name }}</option>
          </select>
        </label>
        <label class="row">
          <span class="muted">补话延迟</span>
          <input v-fill type="range" min="120" max="1200" step="20" v-model.number="delay" style="width: 88px" />
          <small>{{ delay }} ms</small>
        </label>
        <label class="row">
          <input type="checkbox" v-model="active" />
          <span class="muted">允许转移</span>
        </label>
        <label class="row">
          <input type="checkbox" v-model="quick" />
          <span class="muted">短确认先行</span>
        </label>
        <div class="grow" />
        <button
          title="回到起点"
          class="icon small"
          @click="
            () => {
              ms = 0
              playing = false
            }
          "
        >
          <RotateCcw class="sm" />
        </button>
        <button class="outline small" @click="play">
          <Pause v-if="playing" class="sm" />
          <Play v-else class="sm" />
          {{ playing ? '暂停' : '播放' }}
        </button>
      </div>

      <div class="l2-sub-scroll">
        <div class="row playhead">
          <input
            v-model.number="ms"
            aria-label="回放位置"
            v-fill
            type="range"
            min="0"
            max="2200"
            class="grow"
            @input="playing = false"
          />
          <strong>{{ ms }} ms</strong>
        </div>

        <article
          class="beat"
          v-for="[time, name, text] in ordered"
          :key="name + time"
          :class="{ future: time > ms }"
          @click="
            () => {
              ms = time
              playing = false
            }
          "
        >
          <small>{{ time }} ms</small>
          <strong>{{ name }}</strong>
          <p>{{ text }}</p>
        </article>
      </div>
    </div>

    <Teleport v-if="workspace === 'lab'" to="#studio-right-panel">
      <div class="l2-preview-pane">
        <header class="l2-preview-head">
          <ScanFace class="sm" />
          <h2>Actor 快照</h2>
          <small class="muted">小鸽子</small>
          <div class="grow" />
          <button type="button" class="icon small" aria-label="收起快照" @click="studioLayout.labPreviewOpen = false">
            <X class="sm" />
          </button>
        </header>
        <div class="l2-preview-scroll state">
          <h3>稳定背景</h3>
          <p>{{ variants[0].parts.find((p) => p.id === 'p' && p.active)?.body || '未指定人格基线' }}</p>
          <div class="row">
            <b>Focus</b>
            <span class="grow" />
            {{ active && ms >= 90 ? '私聊 · 阿澈' : focus }}
          </div>
          <h3 class="row">
            <Brain class="sm" />
            长期认知
          </h3>
          <p>{{ s.memory }}</p>
          <div class="row">
            <b>Concerns</b>
            <span class="grow" />
            {{ revised ? s.follow || '已解除' : s.concern }}
          </div>
          <h3>
            动态状态
            <span class="accent">{{ ms < 90 ? '平静' : revised ? s.later : s.initial }}</span>
          </h3>
          <div class="row vad" v-for="(k, i) in ['效价', '唤醒', '掌控']" :key="k">
            {{ k }}
            <div class="grow">
              <i :style="{ width: 100 * (ms < 90 ? 0.5 : (revised ? s.revised : s.vad)[i]) + '%' }" />
            </div>
            {{ (ms < 90 ? 0.5 : (revised ? s.revised : s.vad)[i]).toFixed(2) }}
          </div>
          <h3>已交付的表达</h3>
          <p v-if="fastDelivered">{{ s.draft }}</p>
          <p v-if="received">{{ s.reply }}</p>
          <p v-if="!received && !fastDelivered" class="muted">暂无交付证据</p>
        </div>
      </div>
    </Teleport>
  </template>

  <!-- Standalone 3-column layout preserved for apps/studio -->
  <div v-else class="lab-grid actor-lab">
    <section class="injections">
      <header class="pane-title">
        <Radio />
        <h2>感知事件</h2>
      </header>
      <div class="lab-scroll">
        <div class="controls">
          <label>
            场景
            <select v-model.number="scenario">
              <option v-for="(item, i) in scenes" :value="i" :key="i">{{ item.name }}</option>
            </select>
          </label>
          <p>{{ s.message }}</p>
          <label>
            补话延迟
            <input v-fill type="range" min="120" max="1200" step="20" v-model.number="delay" />
            {{ delay }} ms
          </label>
          <p>{{ s.extra }}</p>
        </div>
        <h3>注意力与决策</h3>
        <div class="controls">
          <label>
            当前 Focus
            <select v-model="focus">
              <option>私聊 · 阿澈</option>
              <option>群聊 · 自习室</option>
              <option>游戏 · 专注</option>
            </select>
          </label>
          <label>
            Decision Model
            <select v-model="decision">
              <option v-for="m in models" :key="m">{{ m }}</option>
            </select>
          </label>
          <label>
            允许转移到当前会话
            <input type="checkbox" v-model="active" />
          </label>
          <label>
            允许短确认先行
            <input type="checkbox" v-model="quick" />
          </label>
          <label>
            最终回复回执
            <select v-model="receipt">
              <option>成功</option>
              <option>失败</option>
            </select>
          </label>
        </div>
      </div>
    </section>
    <section>
      <header class="pane-title">
        <Clock3 />
        <h2>双路径回放</h2>
        <div class="grow" />
        <small>0.4 ×</small>
        <button
          title="回到起点"
          class="icon"
          @click="
            () => {
              ms = 0
              playing = false
            }
          "
        >
          <RotateCcw />
        </button>
        <button class="outline" @click="play">
          <Pause v-if="playing" />
          <Play v-else />
          {{ playing ? '暂停' : '播放' }}
        </button>
      </header>
      <div class="lab-scroll">
        <div class="row playhead">
          <input
            v-model.number="ms"
            aria-label="回放位置"
            v-fill
            type="range"
            min="0"
            max="2200"
            class="grow"
            @input="playing = false"
          />
          <strong>{{ ms }} ms</strong>
        </div>
        <article
          class="beat"
          v-for="[time, name, text] in ordered"
          :key="name + time"
          :class="{ future: time > ms }"
          @click="
            () => {
              ms = time
              playing = false
            }
          "
        >
          <small>{{ time }} ms</small>
          <strong>{{ name }}</strong>
          <p>{{ text }}</p>
        </article>
      </div>
    </section>
    <section>
      <header class="pane-title">
        <ScanFace />
        <h2>Actor 快照</h2>
        <small>小鸽子</small>
      </header>
      <div class="lab-scroll state">
        <h3>稳定背景</h3>
        <p>{{ variants[0].parts.find((p) => p.id === 'p' && p.active)?.body || '未指定人格基线' }}</p>
        <div class="row">
          <b>Focus</b>
          <span class="grow" />
          {{ active && ms >= 90 ? '私聊 · 阿澈' : focus }}
        </div>
        <h3 class="row">
          <Brain />
          长期认知
        </h3>
        <p>{{ s.memory }}</p>
        <div class="row">
          <b>Concerns</b>
          <span class="grow" />
          {{ revised ? s.follow || '已解除' : s.concern }}
        </div>
        <h3>
          动态状态　
          <span class="accent">{{ ms < 90 ? '平静' : revised ? s.later : s.initial }}</span>
        </h3>
        <div class="row vad" v-for="(k, i) in ['效价', '唤醒', '掌控']" :key="k">
          {{ k }}
          <div class="grow">
            <i :style="{ width: 100 * (ms < 90 ? 0.5 : (revised ? s.revised : s.vad)[i]) + '%' }" />
          </div>
          {{ (ms < 90 ? 0.5 : (revised ? s.revised : s.vad)[i]).toFixed(2) }}
        </div>
        <h3>已交付的表达</h3>
        <p v-if="fastDelivered">{{ s.draft }}</p>
        <p v-if="received">{{ s.reply }}</p>
        <p v-if="!received && !fastDelivered" class="muted">暂无交付证据</p>
      </div>
    </section>
  </div>
</template>
<style scoped>
.controls {
  display: grid;
  gap: 20px;
  margin: 12px 0 32px;
}
.controls label {
  display: flex;
  align-items: center;
  gap: 16px;
}
.controls label > * {
  margin-left: auto;
}
.controls p {
  padding: 18px;
  border-left: 3px solid var(--blue);
  background: var(--panel);
  line-height: 1.8;
}
h3 {
  font-size: 15px;
  margin: 18px 0;
  padding-top: 12px;
}
.playhead {
  margin: 10px 0 32px;
  gap: 22px;
}
.playhead input {
  height: 18px;
}
.playhead strong {
  width: 70px;
}
.beat {
  border-left: 2px solid var(--focus);
  padding: 12px 0 18px 24px;
  cursor: pointer;
  line-height: 1.8;
  margin-left: 5px;
  position: relative;
}
.beat:before {
  content: '';
  position: absolute;
  top: 19px;
  left: -6px;
  background: var(--focus);
  border: 2px solid var(--panel);
  border-radius: 50%;
  width: 7px;
  height: 7px;
}
.beat small {
  margin-right: 18px;
  color: var(--accent);
}
.beat p,
.state p {
  margin: 9px 0;
  color: var(--text);
  line-height: 1.9;
}
.beat.future {
  opacity: 0.48;
}
.beat:hover {
  background: var(--bar);
}
.state h3 {
  border-top: 1px solid var(--line);
  padding-top: 24px;
  margin-top: 26px;
}
.state h3:first-child {
  border: 0;
  margin-top: 0;
  padding-top: 8px;
}
.state .row {
  margin: 16px 0;
  gap: 12px;
}
.vad div {
  height: 6px;
  border-radius: 3px;
  background: var(--field);
}
.vad i {
  display: block;
  background: var(--rose);
  height: 100%;
  border-radius: 3px;
}
.actor-inline-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding: 10px 20px;
  border-bottom: 1px solid var(--line);
  background: var(--panel);
  font-size: 13px;
}
</style>
