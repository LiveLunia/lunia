<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Boxes, Router, Image, Check, X } from 'lucide-vue-next'
import { assets, rank } from '../mocks/actor'
import { clone, restore, stash, studioEmbedded, workspace } from '../stores/studio'
import { studioLayout } from '../stores/layout'
const list = ref(restore('assets', clone(assets)))
const text = ref('找个无辜又有点心虚的表情'),
  collection = ref('Stickers'),
  recent = ref(true),
  threshold = ref(0.65),
  k = ref(4)
const route = computed(() => (/表情|贴纸/.test(text.value) ? 'sticker.select' : '未匹配'))
const candidates = computed(() =>
  route.value === 'sticker.select'
    ? rank(list.value, text.value, collection.value, recent.value, threshold.value, k.value)
    : [],
)
const picked = ref(''),
  step = ref(0)
const pick = computed(() => candidates.value.find((a) => a.id === picked.value))
const record = computed(() => list.value.find((a) => a.id === picked.value))
watch([candidates, picked], () => {
  step.value = 0
})
watch(
  candidates,
  (l) => {
    if (!l.some((a) => a.id === picked.value)) picked.value = l[0]?.id ?? ''
  },
  { immediate: true },
)
watch(list, () => stash('assets', list.value), { deep: true })
</script>
<template>
  <!-- Embedded Centered L2 Layout: Intent Routing + Candidates in Center, Decision & Tool JSON in Right Floating Panel -->
  <template v-if="studioEmbedded">
    <div class="l2-sub-main">
      <div class="cap-top-bar">
        <div class="row" style="width: 100%">
          <Router class="sm" />
          <strong style="font-size: 13.5px">自然语言意图</strong>
          <div class="grow" />
          <small class="muted">Tool LLM 路由：</small>
          <strong class="accent">{{ route }}</strong>
        </div>
        <textarea v-model="text" rows="2" aria-label="自然语言意图" />
        <div class="row cap-filters">
          <label class="row">
            <span class="muted">集合</span>
            <select v-model="collection">
              <option>Stickers</option>
              <option>Illustrations</option>
            </select>
          </label>
          <label class="row">
            <span class="muted">最低相似度</span>
            <input v-fill type="range" v-model.number="threshold" min="0" max="1" step=".01" style="width: 82px" />
            <small>{{ threshold.toFixed(2) }}</small>
          </label>
          <label class="row">
            <span class="muted">Top K</span>
            <select v-model.number="k">
              <option>1</option>
              <option>2</option>
              <option>4</option>
              <option>8</option>
            </select>
          </label>
          <label class="row">
            <input type="checkbox" v-model="recent" />
            <span class="muted">排除最近使用</span>
          </label>
        </div>
      </div>

      <div class="l2-sub-scroll">
        <div class="row" style="margin-bottom: 12px">
          <Image class="sm" />
          <strong style="font-size: 13.5px">资源候选</strong>
          <small class="muted">{{ candidates.length }} 项</small>
          <div class="grow" />
          <button class="outline small" @click="picked = ''">放弃选择</button>
        </div>

        <button
          v-for="a in candidates"
          :key="a.id"
          class="asset"
          :class="{ on: picked === a.id }"
          @click="picked = a.id"
        >
          <b :style="{ color: 'var(--' + a.color + ')' }">{{ a.face }}</b>
          <strong>
            {{ a.name }}
            <small>#{{ a.id }}　{{ a.tags }}</small>
          </strong>
          <div class="grow" />
          {{ a.score.toFixed(2) }}
          <Check v-if="picked === a.id" />
        </button>

        <p v-if="!candidates.length">
          {{
            route === '未匹配'
              ? '意图没有指向表情能力，停止分发。'
              : '当前条件下无候选，可降低阈值或更换集合。'
          }}
        </p>

        <template v-if="record">
          <h3>编辑元数据</h3>
          <label>
            描述
            <input v-model="record.name" class="grow" />
          </label>
          <label>
            标签
            <input
              :value="record.tags"
              @change="record.tags = ($event.target as HTMLInputElement).value"
              class="grow"
            />
          </label>
          <label>
            近期使用
            <input type="checkbox" v-model="record.recent" />
          </label>
        </template>
      </div>
    </div>

    <Teleport v-if="workspace === 'lab'" to="#studio-right-panel">
      <div class="l2-preview-pane">
        <header class="l2-preview-head">
          <Boxes class="sm" />
          <h2>决策与回填</h2>
          <div class="grow" />
          <button type="button" class="icon small" aria-label="收起决策回填" @click="studioLayout.labPreviewOpen = false">
            <X class="sm" />
          </button>
        </header>
        <div class="l2-preview-scroll">
          <h3>Decision Model</h3>
          <p>{{ pick ? '选择「' + pick.name + '」，允许人工改选或放弃。' : '本次不使用表情。' }}</p>
          <h3>Harness · 工具结果</h3>
          <pre>{{
            JSON.stringify(
              {
                tool_call_id: 'call_62',
                found: !!pick,
                resource_id: pick ? 'res_' + pick.id : null,
                description: pick?.name,
              },
              null,
              2,
            )
          }}</pre>
          <button class="primary" :disabled="!pick || !!step" @click="step = 1">模拟提交行为</button>
          <div class="row" v-if="step === 1" style="margin-top: 10px">
            <button class="outline" @click="step = 2">确认送达</button>
            <button class="outline" @click="step = 3">模拟失败</button>
          </div>
          <h3>角色经历</h3>
          <p>
            {{
              step === 2
                ? '已发送「' + pick?.name + '」。'
                : step === 3
                  ? '发送失败，不记录为已发送。'
                  : step === 1
                    ? '等待平台回执。'
                    : '尚未交付，仅回填选择结果。'
            }}
          </p>
        </div>
      </div>
    </Teleport>
  </template>

  <!-- Standalone 3-column layout preserved -->
  <div v-else class="lab-grid">
    <section class="injections">
      <header class="pane-title">
        <Router />
        <h2>能力路由</h2>
      </header>
      <div class="lab-scroll">
        <h3>自然语言意图</h3>
        <textarea v-model="text" rows="3" aria-label="自然语言意图" />
        <div class="row">
          Tool LLM
          <span class="grow" />
          <strong class="accent">{{ route }}</strong>
        </div>
        <h3>资源条件</h3>
        <label>
          逻辑集合
          <select v-model="collection">
            <option>Stickers</option>
            <option>Illustrations</option>
          </select>
        </label>
        <label>
          最低相似度
          <input v-fill type="range" v-model.number="threshold" min="0" max="1" step=".01" />
          {{ threshold.toFixed(2) }}
        </label>
        <label>
          Top K
          <select v-model.number="k">
            <option>1</option>
            <option>2</option>
            <option>4</option>
            <option>8</option>
          </select>
        </label>
        <label>
          排除最近使用
          <input type="checkbox" v-model="recent" />
        </label>
        <p>本地用关键词和标签模拟路由与相似度。先按用途限定集合，再检索候选。</p>
      </div>
    </section>
    <section>
      <header class="pane-title">
        <Image />
        <h2>资源候选</h2>
        <small>{{ candidates.length }} 项</small>
      </header>
      <div class="lab-scroll">
        <button
          v-for="a in candidates"
          :key="a.id"
          class="asset"
          :class="{ on: picked === a.id }"
          @click="picked = a.id"
        >
          <b :style="{ color: 'var(--' + a.color + ')' }">{{ a.face }}</b>
          <strong>
            {{ a.name }}
            <small>#{{ a.id }}　{{ a.tags }}</small>
          </strong>
          <div class="grow" />
          {{ a.score.toFixed(2) }}
          <Check v-if="picked === a.id" />
        </button>
        <p v-if="!candidates.length">
          {{
            route === '未匹配'
              ? '意图没有指向表情能力，停止分发。'
              : '当前条件下无候选，可降低阈值或更换集合。'
          }}
        </p>
        <button class="outline" @click="picked = ''">放弃选择</button>
        <template v-if="record">
          <h3>编辑元数据</h3>
          <label>
            描述
            <input v-model="record.name" class="grow" />
          </label>
          <label>
            标签
            <input
              :value="record.tags"
              @change="record.tags = ($event.target as HTMLInputElement).value"
              class="grow"
            />
          </label>
          <label>
            近期使用
            <input type="checkbox" v-model="record.recent" />
          </label>
        </template>
      </div>
    </section>
    <section>
      <header class="pane-title">
        <Boxes />
        <h2>决策与回填</h2>
      </header>
      <div class="lab-scroll">
        <h3>Decision Model</h3>
        <p>{{ pick ? '选择「' + pick.name + '」，允许人工改选或放弃。' : '本次不使用表情。' }}</p>
        <h3>Harness · 工具结果</h3>
        <pre>{{
          JSON.stringify(
            {
              tool_call_id: 'call_62',
              found: !!pick,
              resource_id: pick ? 'res_' + pick.id : null,
              description: pick?.name,
            },
            null,
            2,
          )
        }}</pre>
        <button class="primary" :disabled="!pick || !!step" @click="step = 1">模拟提交行为</button>
        <div class="row" v-if="step === 1">
          <button class="outline" @click="step = 2">确认送达</button>
          <button class="outline" @click="step = 3">模拟失败</button>
        </div>
        <h3>角色经历</h3>
        <p>
          {{
            step === 2
              ? '已发送「' + pick?.name + '」。'
              : step === 3
                ? '发送失败，不记录为已发送。'
                : step === 1
                  ? '等待平台回执。'
                  : '尚未交付，仅回填选择结果。'
          }}
        </p>
      </div>
    </section>
  </div>
</template>
<style scoped>
h3 {
  margin: 16px 0;
  font-size: 15px;
}
h3:not(:first-child) {
  margin-top: 32px;
  border-top: 1px solid var(--line);
  padding-top: 24px;
}
label,
.lab-scroll > .row {
  display: flex;
  align-items: center;
  gap: 16px;
  margin: 18px 0;
}
label > * {
  margin-left: auto;
}
textarea {
  width: 100%;
}
p,
pre {
  line-height: 1.9;
  color: var(--text);
  margin: 20px 0;
}
pre {
  background: var(--field);
  padding: 18px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.asset {
  justify-content: start;
  width: 100%;
  height: 100px;
  padding: 15px 24px;
  gap: 20px;
  margin-bottom: 12px;
  border: 1px solid var(--line);
}
.asset b {
  font-size: 22px;
  width: 100px;
}
.asset small {
  display: block;
  margin-top: 8px;
  font-weight: 400;
}
.asset strong {
  text-align: left;
}
.cap-top-bar {
  display: grid;
  gap: 10px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--line);
  background: var(--field);
}
.cap-filters {
  flex-wrap: wrap;
  gap: 14px;
  font-size: 13px;
}
.cap-filters label {
  margin: 0;
  gap: 8px;
}
</style>
