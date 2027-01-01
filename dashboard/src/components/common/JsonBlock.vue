<template>
  <div class="json-block" :class="{ 'is-structured': mode !== 'plain' }">
    <div class="json-toolbar">
      <span v-if="badge" class="json-badge">{{ badge }}</span>
      <v-btn
        v-if="copyText"
        size="x-small"
        variant="text"
        icon="mdi-content-copy"
        class="json-copy-btn"
        title="复制内容"
        @click="copy"
      />
    </div>

    <template v-if="mode === 'json' || mode === 'loose'">
      <pre class="json-pre" :style="{ maxHeight: maxHeightPx }" v-html="highlighted" />
    </template>

    <template v-else-if="mode === 'truncated'">
      <pre class="json-pre" :style="{ maxHeight: maxHeightPx }" v-html="highlighted" />
      <div class="json-truncated-note">
        <v-icon size="12">mdi-content-cut</v-icon>
        <span>中间省略 {{ truncation?.chars || 0 }} 字符</span>
        <span v-if="truncation?.path" class="json-path mono" :title="truncation.path">
          完整输出：{{ truncation.path }}
        </span>
      </div>
      <template v-if="truncation?.tail">
        <div class="json-tail-label">末尾片段</div>
        <pre class="json-pre json-tail" v-html="tailHighlighted" />
      </template>
    </template>

    <pre v-else class="json-pre json-pre--plain" :style="{ maxHeight: maxHeightPx }">{{ raw }}</pre>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useUiStore } from '@/stores/ui'

const props = withDefaults(
  defineProps<{
    value: unknown
    maxHeight?: number
  }>(),
  { maxHeight: 220 },
)

const ui = useUiStore()
const copied = ref(false)

type Truncation = { chars: number; path: string; tail: string }
type DisplayMode = 'json' | 'truncated' | 'loose' | 'plain'

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function highlightJsonText(text: string): string {
  const tokenRe =
    /("(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?/g
  let out = ''
  let last = 0
  for (const match of text.matchAll(tokenRe)) {
    const index = match.index ?? 0
    out += escapeHtml(text.slice(last, index))
    const token = match[0]
    if (match[1]) {
      const cls = match[2] ? 'json-key' : 'json-string'
      out += `<span class="${cls}">${escapeHtml(match[1])}</span>`
      if (match[2]) out += escapeHtml(match[2])
    } else if (match[3]) {
      out += `<span class="json-bool">${escapeHtml(token)}</span>`
    } else {
      out += `<span class="json-number">${escapeHtml(token)}</span>`
    }
    last = index + token.length
  }
  out += escapeHtml(text.slice(last))
  return out
}

function prettyLooseJson(input: string): string {
  let out = ''
  let indent = 0
  let inString = false
  let escaped = false
  const pad = () => '  '.repeat(indent)
  const skipSpaces = (from: number) => {
    let i = from
    while (i < input.length && /\s/.test(input[i])) i += 1
    return i
  }

  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i]
    if (inString) {
      out += ch
      if (escaped) escaped = false
      else if (ch === '\\') escaped = true
      else if (ch === '"') inString = false
      continue
    }
    if (ch === '"') {
      inString = true
      out += ch
    } else if (ch === '{' || ch === '[') {
      out += ch
      indent += 1
      const next = skipSpaces(i + 1)
      const closing = ch === '{' ? '}' : ']'
      if (input[next] === closing) {
        out += input[next]
        i = next
        indent -= 1
      } else {
        out += `\n${pad()}`
      }
    } else if (ch === '}' || ch === ']') {
      indent = Math.max(0, indent - 1)
      out = out.replace(/\n[ \t]*$/, '')
      out += `\n${pad()}${ch}`
    } else if (ch === ',') {
      out += `,\n${pad()}`
    } else if (ch === ':') {
      out += ': '
    } else if (ch === ' ' || ch === '\n' || ch === '\r' || ch === '\t') {
      continue
    } else {
      out += ch
    }
  }
  return out.trim()
}

function parseTruncated(raw: string): Truncation | null {
  const marker = /\n?\.\.\.\[truncated\s+(\d+)\s+chars(?:;\s*full output saved to\s+([^\]]+))?\]\.\.\.\n?/
  const match = marker.exec(raw)
  if (!match) return null
  return {
    chars: Number(match[1] || 0),
    path: String(match[2] || '').trim(),
    tail: raw.slice((match.index ?? 0) + match[0].length).trim(),
  }
}

function looksLikeJsonText(trimmed: string): boolean {
  if (trimmed.startsWith('{')) return true
  if (trimmed.startsWith('[')) {
    const rest = trimmed.slice(1).trimStart()
    if (!rest) return true
    return (
      rest.startsWith(']') ||
      rest.startsWith('{') ||
      rest.startsWith('[') ||
      rest.startsWith('"') ||
      rest.startsWith('-') ||
      /^[0-9tfn]/.test(rest)
    )
  }
  return false
}

const display = computed<{
  mode: DisplayMode
  data: any
  raw: string
  text: string
  truncation: Truncation | null
}>(() => {
  const value = props.value
  if (value === null || value === undefined) {
    return { mode: 'plain', data: null, raw: '', text: '', truncation: null }
  }
  if (typeof value === 'object') {
    let text = ''
    try {
      text = JSON.stringify(value, null, 2)
    } catch {
      text = String(value)
    }
    return { mode: 'json', data: value, raw: text, text, truncation: null }
  }
  if (typeof value !== 'string') {
    const raw = String(value)
    return { mode: 'plain', data: null, raw, text: raw, truncation: null }
  }
  if (!looksLikeJsonText(value.trim())) {
    return { mode: 'plain', data: null, raw: value, text: value, truncation: null }
  }
  try {
    const data = JSON.parse(value)
    return {
      mode: 'json',
      data,
      raw: value,
      text: JSON.stringify(data, null, 2),
      truncation: null,
    }
  } catch {
    const trunc = parseTruncated(value)
    if (trunc) {
      const marker = /\n?\.\.\.\[truncated\s+\d+\s+chars(?:;\s*full output saved to[^\]]+)?\]\.\.\.\n?/
      const head = value.slice(0, marker.exec(value)?.index ?? value.length)
      return {
        mode: 'truncated',
        data: null,
        raw: value,
        text: prettyLooseJson(head),
        truncation: trunc,
      }
    }
    return {
      mode: 'loose',
      data: null,
      raw: value,
      text: prettyLooseJson(value),
      truncation: null,
    }
  }
})

const mode = computed(() => display.value.mode)
const raw = computed(() => display.value.raw)
const truncation = computed(() => display.value.truncation)
const maxHeightPx = computed(() => `${props.maxHeight}px`)

const badge = computed(() => {
  const d = display.value
  if (d.mode === 'plain') return ''
  if (d.mode === 'truncated') return 'JSON · 截断预览'
  if (d.mode === 'loose') return 'JSON 格式预览'
  if (Array.isArray(d.data)) return `JSON · 数组 ${d.data.length} 项`
  if (d.data && typeof d.data === 'object') {
    return `JSON · ${Object.keys(d.data).length} 个字段`
  }
  return 'JSON'
})

const highlighted = computed(() => highlightJsonText(display.value.text))
const tailHighlighted = computed(() => highlightJsonText(truncation.value?.tail || ''))

const copyText = computed(() => {
  const d = display.value
  if (d.mode === 'truncated' && d.truncation) {
    const parts = [d.text]
    parts.push(
      `...[truncated ${d.truncation.chars} chars${
        d.truncation.path ? `; full output saved to ${d.truncation.path}` : ''
      }]...`,
    )
    if (d.truncation.tail) parts.push(d.truncation.tail)
    return parts.join('\n')
  }
  return d.text
})

async function copy() {
  try {
    await navigator.clipboard.writeText(copyText.value)
    copied.value = true
    ui.notify('已复制到剪贴板')
    window.setTimeout(() => (copied.value = false), 1200)
  } catch {
    ui.notify('复制失败', 'error')
  }
}
</script>

<style scoped>
.json-block {
  position: relative;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  overflow: hidden;
}
.json-toolbar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  padding: 3px 4px 0;
  min-height: 22px;
}
.json-badge {
  margin-right: auto;
  padding-left: 8px;
  font-size: 10px;
  letter-spacing: 0.02em;
  color: var(--alice-subtle);
}
.json-copy-btn {
  opacity: 0.65;
}
.json-copy-btn:hover {
  opacity: 1;
}
.json-pre {
  margin: 0;
  padding: 4px 10px 9px;
  overflow: auto;
  font-family: var(--alice-font-mono);
  font-size: 11.5px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
}
.json-pre--plain {
  padding-top: 8px;
  white-space: pre-wrap;
  color: rgb(var(--v-theme-on-surface));
}
.json-pre :deep(.json-key) {
  color: rgb(var(--v-theme-primary));
}
.json-pre :deep(.json-string) {
  color: rgb(var(--v-theme-success));
}
.json-pre :deep(.json-number) {
  color: rgb(var(--v-theme-warning));
}
.json-pre :deep(.json-bool) {
  color: rgb(var(--v-theme-info));
  font-weight: 600;
}
.json-truncated-note {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 5px 10px;
  border-top: 1px dashed var(--alice-border);
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.json-path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
.json-tail-label {
  padding: 4px 10px 0;
  color: var(--alice-subtle);
  font-size: 10px;
}
.json-tail {
  max-height: 90px;
  opacity: 0.85;
}
</style>
