<script setup lang="ts">
import { ref } from 'vue'
import { X, Keyboard } from 'lucide-vue-next'
import { commands, ids, keys, chord, defaults, saveKeys, gestures, type Cmd } from '../commands/keyboard'
defineEmits(['close'])
const active = ref<Cmd>()
const error = ref('')
const names = { pan: '平移画布', cut: '划线切断', relay: '划线中继', lazy: '快速连线', preview: '查看输出' }
function assign(e: KeyboardEvent, id: Cmd) {
  if (active.value !== id) return
  e.preventDefault()
  e.stopPropagation()
  if (e.code === 'Escape') {
    active.value = undefined
    return
  }
  if (/^(Control|Alt|Shift|Meta)/.test(e.code)) return
  const value = chord(e)
  const used = ids.find((c) => c !== id && keys[c] === value)
  if (used) {
    error.value = '已绑定至 ' + commands[used][0]
    return
  }
  keys[id] = value
  error.value = ''
  active.value = undefined
  saveKeys()
}
function change(id: keyof typeof gestures, e: Event) {
  const next = (e.target as HTMLSelectElement).value
  const other = (Object.keys(gestures) as (keyof typeof gestures)[]).find((k) => gestures[k] === next)
  if (other) gestures[other] = gestures[id]
  gestures[id] = next
  saveKeys()
}
</script>
<template>
  <div class="overlay" @mousedown.self="$emit('close')">
    <section class="dialog shortcuts" role="dialog" aria-label="键盘与鼠标">
      <header>
        <Keyboard />
        <h2>键盘与鼠标</h2>
        <span class="muted">75% 配列</span>
        <button
          @click="
            () => {
              Object.assign(keys, defaults)
              saveKeys()
            }
          "
        >
          重置键位
        </button>
        <button class="icon" @click="$emit('close')"><X /></button>
      </header>
      <div class="tips">
        空白处左拖完整框选，向左拖交叉框选。Shift 追加，Ctrl 减选。B
        键可分两次点击确定范围。中键拖动平移，滚轮缩放。双击节点标题重命名。轻按 Q 或 V
        保留轮盘，按住并指向菜单项后松开执行。
      </div>
      <div class="bindings">
        <label v-for="(title, id) in names" :key="id">
          {{ title }}
          <select :value="gestures[id]" @change="change(id, $event)">
            <option
              v-for="v in [
                'Alt+左键',
                'Ctrl+右键',
                'Shift+右键',
                'Alt+右键',
                'Ctrl+Shift+左键',
                'Ctrl+Alt+左键',
              ]"
              :key="v"
            >
              {{ v }}
            </option>
          </select>
        </label>
      </div>
      <div class="tips">
        点击键位后按下新组合。浏览器或系统可能保留部分功能键。
        <span class="bad">{{ error }}</span>
      </div>
      <div class="bindings">
        <label v-for="id in ids" :key="id">
          {{ commands[id][0] }}
          <button
            class="small outline"
            :disabled="id === 'cancel'"
            @click="active = id"
            @blur="active = undefined"
            @keydown="assign($event, id)"
          >
            {{ active === id ? '按下组合' : keys[id] || '未绑定' }}
          </button>
        </label>
      </div>
    </section>
  </div>
</template>
<style scoped>
.shortcuts {
  width: 780px;
}
.bindings {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 32px;
  padding: 18px 24px;
}
.bindings label {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13px;
}
.tips {
  background: var(--bar);
  color: var(--muted);
  padding: 15px 24px;
  font-size: 13px;
  line-height: 1.9;
}
.bindings button {
  min-width: 104px;
}
.shortcuts h2 {
  margin-right: auto;
}
</style>
