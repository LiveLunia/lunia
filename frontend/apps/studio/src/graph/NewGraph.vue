<script setup lang="ts">
import { ref } from 'vue'
import { X, FolderOpen } from 'lucide-vue-next'
import { parseGraphFile } from '../domain/graphFile'
import type { Graph } from '../domain/graph'
import { graphNames, stash } from '../stores/studio'
const emit = defineEmits(['close', 'create'])
const title = ref('未命名工作流')
const error = ref('')
const file = ref<Graph>()
async function read(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0]
  if (!f) return
  error.value = ''
  file.value = undefined
  try {
    if (f.size > 2_000_000) throw Error()
    const data = parseGraphFile(await f.text())
    file.value = data.graph
    title.value = data.name + ' 副本'
  } catch {
    error.value = '无法导入。请选择 Studio 导出的有效 JSON 文件（2 MB 以内）。'
  }
}
function create() {
  const name = title.value.trim(),
    id = graphNames.length
  if (!name || graphNames.includes(name)) {
    error.value = '请使用一个新的名称'
    return
  }
  if (!stash('graph.' + id, file.value ?? { nodes: [], edges: [], frames: [] })) return
  if (!stash('files', [...graphNames.slice(5), name])) return
  graphNames.push(name)
  emit('create', id)
}
</script>
<template>
  <div class="overlay" @mousedown.self="emit('close')">
    <section class="dialog">
      <header>
        <FolderOpen />
        <h2>新建工作流</h2>
        <button class="icon" @click="emit('close')"><X /></button>
      </header>
      <form @submit.prevent="create">
        <label class="row">
          名称
          <input
            aria-label="工作流名称"
            v-model="title"
            class="grow"
            maxlength="32"
            required
            @input="error = ''"
          />
        </label>
        <label class="row">
          从文件导入（可选）
          <input type="file" accept=".json" @change="read" />
        </label>
        <div class="row">
          <span v-if="error" class="bad">{{ error }}</span>
          <small v-else>
            {{ file ? file.nodes.length + ' 个节点，' + file.edges.length + ' 条连线' : '默认创建空白画布' }}
          </small>
          <div class="grow" />
          <button class="primary" type="submit">创建</button>
        </div>
      </form>
    </section>
  </div>
</template>
<style scoped>
form {
  padding: 24px;
  display: grid;
  gap: 24px;
}
label {
  gap: 16px;
}
</style>
