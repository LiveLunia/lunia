<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import { ArrowLeft, Workflow, FlaskConical, ChartNoAxesCombined, Moon, Sun, Keyboard, Check, X } from 'lucide-vue-next'
import GraphEditor from './graph/GraphEditor.vue'
import LabPage from './lab/LabPage.vue'
import BenchmarkPage from './benchmark/BenchmarkPage.vue'
import KeysDialog from './components/KeysDialog.vue'
import { workspace, dark, notice, openKeys } from './stores/studio'
import { dispatchKey } from './commands/keyboard'

const tabs = [
  ['graph', 'Graph Editor', Workflow, GraphEditor],
  ['lab', 'Lab', FlaskConical, LabPage],
  ['benchmark', 'Benchmark', ChartNoAxesCombined, BenchmarkPage],
] as const
onMounted(() => window.addEventListener('keydown', dispatchKey))
onUnmounted(() => window.removeEventListener('keydown', dispatchKey))
</script>
<template>
  <header class="mast row">
    <div class="row brand-group">
      <a class="back-webui row" href="/" title="返回 Lunia WebUI">
        <ArrowLeft class="sm" />
        <span class="wide">工作台</span>
      </a>
      <span class="divider wide"></span>
      <div class="brand row">
        <b>Lunia</b>
        Studio
      </div>
    </div>
    <nav class="row">
      <button
        v-for="[id, title, icon] in tabs"
        :key="id"
        :class="{ current: workspace === id }"
        :aria-current="workspace === id ? 'page' : undefined"
        @click="workspace = id"
      >
        <component :is="icon" />
        {{ title }}
      </button>
    </nav>
    <div class="row utilities">
      <button class="icon" title="键盘与鼠标设置  F1" @click="openKeys = true"><Keyboard /></button>
      <button class="icon" :title="dark ? '切换至浅色模式' : '切换至深色模式'" @click="dark = !dark">
        <Sun v-if="dark" />
        <Moon v-else />
      </button>
      <span class="divider"></span>
      <div id="primary"></div>
    </div>
  </header>
  <main>
    <KeepAlive><component :is="tabs.find((t) => t[0] === workspace)![3]" /></KeepAlive>
  </main>
  <KeysDialog v-if="openKeys" @close="openKeys = false" />
  <Transition name="pop">
    <div v-if="notice" class="toast row" role="status">
      <Check />
      {{ notice }}
      <button class="icon" @click="notice = ''"><X /></button>
    </div>
  </Transition>
</template>
