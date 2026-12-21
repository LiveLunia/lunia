<script setup lang="ts">
import { defaultKeymap, history, historyKeymap } from '@codemirror/commands'
import { markdown } from '@codemirror/lang-markdown'
import { xml } from '@codemirror/lang-xml'
import { yaml } from '@codemirror/lang-yaml'
import {
  bracketMatching,
  defaultHighlightStyle,
  foldGutter,
  foldKeymap,
  indentOnInput,
  syntaxHighlighting,
} from '@codemirror/language'
import { highlightSelectionMatches, openSearchPanel, search, searchKeymap } from '@codemirror/search'
import { Compartment, EditorState } from '@codemirror/state'
import { EditorView, highlightActiveLine, highlightActiveLineGutter, keymap, lineNumbers } from '@codemirror/view'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    modelValue: string
    language?: 'markdown' | 'yaml' | 'xml'
    readonly?: boolean
    minHeight?: string
    showFolding?: boolean
    showLineNumbers?: boolean
    comfortablePadding?: boolean
  }>(),
  {
    language: 'markdown',
    readonly: false,
    minHeight: '100%',
    showFolding: false,
    showLineNumbers: true,
    comfortablePadding: true,
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const host = ref<HTMLDivElement | null>(null)
const editorReady = ref(false)
let view: EditorView | null = null
let mountRaf = 0
const langComp = new Compartment()
const themeComp = new Compartment()
const roComp = new Compartment()
const gutterComp = new Compartment()

function getLanguageExt(lang: string) {
  if (lang === 'yaml') return yaml()
  if (lang === 'xml') return xml()
  return markdown()
}

function getGutterExt() {
  const exts = []
  if (props.showLineNumbers) exts.push(lineNumbers(), highlightActiveLineGutter())
  if (props.showFolding) {
    exts.push(
      foldGutter({
        openText: '▾',
        closedText: '▸',
      }),
    )
  }
  return exts
}

function getThemeExt() {
  const isProse = props.language === 'markdown'
  return [
    syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
    EditorView.theme({
      '&': {
        backgroundColor: 'var(--surface-panel)',
        color: isProse ? 'var(--text-prose)' : 'var(--code-text)',
        fontSize: isProse ? 'var(--font-size-editor)' : 'var(--font-size-code)',
        height: '100%',
        minHeight: props.minHeight,
      },
      '.cm-scroller': {
        fontFamily: isProse ? 'var(--font-body)' : 'var(--font-mono)',
        fontWeight: 'var(--font-weight-regular)',
        lineHeight: isProse ? 'var(--leading-editor)' : 'var(--leading-code)',
        minHeight: '100%',
      },
      '.cm-gutters': {
        backgroundColor: 'var(--surface-panel)',
        color: 'var(--text-subtle)',
        borderRight: '1px solid var(--border-subtle)',
        fontFamily: 'var(--font-mono)',
        fontSize: 'var(--font-size-micro)',
        paddingRight: '8px',
        paddingLeft: '8px',
        userSelect: 'none',
      },
      '.cm-foldGutter .cm-gutterElement': {
        padding: '0 4px',
        cursor: 'pointer',
        color: 'var(--text-subtle)',
      },
      '.cm-foldGutter .cm-gutterElement:hover': {
        color: 'var(--accent-primary)',
      },
      '.cm-activeLineGutter': {
        backgroundColor: 'transparent',
        color: 'var(--accent-primary)',
        fontWeight: '500',
      },
      '.cm-activeLine': {
        backgroundColor: 'var(--accent-active-line)',
      },
      '.cm-content': {
        padding: props.comfortablePadding ? (isProse ? '26px 32px' : '18px 24px') : '12px 16px',
        minHeight: '100%',
        caretColor: 'var(--accent-primary)',
      },
      '&.cm-focused': { outline: 'none' },
      '&.cm-focused .cm-selectionBackground, ::selection': {
        backgroundColor: 'var(--accent-selection)',
      },
      '.cm-panels': {
        backgroundColor: 'var(--surface-app)',
        color: 'var(--text-primary)',
        borderBottom: '1px solid var(--border-default)',
      },
      '.cm-search': {
        fontSize: 'var(--font-size-sm)',
        padding: '8px 14px',
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: '6px',
      },
      '.cm-textfield': {
        border: '1px solid var(--border-default)',
        borderRadius: 'var(--radius-tag)',
        backgroundColor: 'var(--surface-panel)',
        color: 'var(--text-primary)',
        padding: '4px 8px',
        fontSize: 'var(--font-size-sm)',
        outline: 'none',
      },
      '.cm-textfield:focus': {
        borderColor: 'var(--border-focus)',
      },
      '.cm-button': {
        backgroundImage: 'none',
        backgroundColor: 'var(--surface-panel)',
        border: '1px solid var(--border-default)',
        borderRadius: 'var(--radius-tag)',
        color: 'var(--text-secondary)',
        padding: '3px 9px',
        fontSize: 'var(--font-size-micro)',
        cursor: 'pointer',
      },
      '.cm-button:hover': {
        borderColor: 'var(--border-strong)',
        color: 'var(--text-primary)',
      },
    }),
  ]
}

function mountEditor() {
  if (view || !host.value) return
  view = new EditorView({
    parent: host.value,
    state: EditorState.create({
      doc: props.modelValue,
      extensions: [
        history(),
        indentOnInput(),
        bracketMatching(),
        highlightActiveLine(),
        highlightSelectionMatches(),
        search({ top: true }),
        EditorView.lineWrapping,
        keymap.of([...defaultKeymap, ...historyKeymap, ...foldKeymap, ...searchKeymap]),
        gutterComp.of(getGutterExt()),
        langComp.of(getLanguageExt(props.language)),
        themeComp.of(getThemeExt()),
        roComp.of(EditorState.readOnly.of(props.readonly)),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) emit('update:modelValue', update.state.doc.toString())
        }),
      ],
    }),
  })
  editorReady.value = true
}

function jumpToLine(lineNum: number) {
  if (!view) mountEditor()
  if (!view) return
  const clamped = Math.max(1, Math.min(lineNum, view.state.doc.lines))
  const line = view.state.doc.line(clamped)
  view.dispatch({
    selection: { anchor: line.from },
    effects: EditorView.scrollIntoView(line.from, { y: 'center' }),
  })
  view.focus()
}

function openSearch() {
  if (!view) mountEditor()
  if (!view) return
  openSearchPanel(view)
}

defineExpose({ jumpToLine, openSearch })

onMounted(() => {
  // Defer CodeMirror DOM construction by 1 frame so route exits from heavy canvases paint immediately
  mountRaf = requestAnimationFrame(() => {
    mountRaf = 0
    mountEditor()
  })
})

watch(
  () => props.modelValue,
  (next) => {
    if (!view) return
    const cur = view.state.doc.toString()
    if (next !== cur) {
      view.dispatch({ changes: { from: 0, to: cur.length, insert: next } })
    }
  },
)

watch(
  () => [props.language, props.showFolding, props.showLineNumbers] as const,
  ([lang]) => {
    view?.dispatch({
      effects: [
        langComp.reconfigure(getLanguageExt(lang)),
        themeComp.reconfigure(getThemeExt()),
        gutterComp.reconfigure(getGutterExt()),
      ],
    })
  },
)

watch(
  () => props.readonly,
  (ro) => {
    view?.dispatch({ effects: roComp.reconfigure(EditorState.readOnly.of(ro)) })
  },
)

onBeforeUnmount(() => {
  if (mountRaf) cancelAnimationFrame(mountRaf)
  mountRaf = 0
  view?.destroy()
  view = null
})
</script>

<template>
  <div class="relative h-full w-full overflow-auto">
    <pre
      v-if="!editorReady"
      aria-hidden="true"
      class="pointer-events-none m-0 min-h-full whitespace-pre-wrap break-words bg-[var(--surface-panel)]"
      :class="
        props.language === 'markdown'
          ? 'px-12 py-[26px] font-sans text-[length:var(--font-size-editor)] leading-[var(--leading-editor)] text-[var(--text-prose)]'
          : 'px-10 py-[18px] font-mono text-[length:var(--font-size-code)] leading-[var(--leading-code)] text-[var(--code-text)]'
      "
    >{{ props.modelValue }}</pre>
    <div ref="host" class="h-full w-full" :class="{ hidden: !editorReady }" />
  </div>
</template>
