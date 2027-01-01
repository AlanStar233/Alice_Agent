<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">日志</h2>
        <div class="page-subtitle">
          实时日志（SSE）与最近日志缓冲 · 毫秒时间格式 YYYY-MM-DD HH:mm:ss.mmm
        </div>
      </div>
      <div class="d-flex ga-2 align-center flex-wrap">
        <v-chip size="small" :color="connected ? 'success' : 'default'" variant="tonal">
          <span class="live-dot" :class="{ 'is-live': connected && !paused }" />
          {{ paused ? '已暂停' : connected ? '实时已连接' : '未连接' }}
        </v-chip>
        <v-btn
          size="small"
          variant="tonal"
          :prepend-icon="paused ? 'mdi-play-outline' : 'mdi-pause'"
          @click="paused = !paused"
        >
          {{ paused ? '继续接收' : '暂停滚动' }}
        </v-btn>
        <v-btn
          size="small"
          variant="tonal"
          prepend-icon="mdi-refresh"
          :loading="loading"
          @click="loadHistory"
        >
          刷新
        </v-btn>
        <v-btn
          size="small"
          variant="tonal"
          color="error"
          prepend-icon="mdi-delete-sweep-outline"
          @click="clearLogs"
        >
          清空视图
        </v-btn>
      </div>
    </div>

    <div class="logs-toolbar-card">
      <div class="logs-level-row">
        <button
          v-for="item in levelChips"
          :key="item.value"
          type="button"
          class="level-chip"
          :class="[`level-chip--${item.value.toLowerCase()}`, { 'is-active': levelFilter === item.value }]"
          @click="levelFilter = item.value"
        >
          <span class="level-chip-dot" />
          <span>{{ item.label }}</span>
          <span class="level-chip-count">{{ item.count }}</span>
        </button>
        <v-spacer />
        <span class="text-caption muted">
          显示 {{ filteredLogs.length }} / {{ logs.length }} 条
        </span>
      </div>

      <div class="logs-filter-row">
        <v-text-field
          v-model="keyword"
          placeholder="搜索消息或来源..."
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          style="max-width: 320px"
        />
        <v-select
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          v-model="loggerFilter"
          :items="loggerOptions"
          label="日志来源"
          density="compact"
          variant="outlined"
          hide-details
          style="max-width: 240px"
        />
        <v-text-field
          :model-value="`${filteredLogs.length}`"
          label="匹配条数"
          density="compact"
          variant="outlined"
          hide-details
          readonly
          style="max-width: 100px"
        />
      </div>
    </div>

    <div class="log-panel">
      <div class="log-table-head">
        <span>时间</span>
        <span>级别</span>
        <span>来源</span>
        <span>消息</span>
        <span />
      </div>
      <div class="log-viewer mono">
        <div
          v-for="(log, idx) in filteredLogs"
          :key="`${log.time}-${idx}`"
          class="log-line"
          :class="`level-${normalizeLevel(log.level).toLowerCase()}`"
        >
          <span class="log-time" :title="formatDateTimeMs(log.time)">
            {{ formatTimeOnlyMs(log.time) }}
          </span>
          <span class="level-tag">{{ normalizeLevel(log.level) }}</span>
          <span class="log-logger" :title="log.logger || ''">
            {{ shortenLogger(log.logger) }}
          </span>
          <span class="log-message" v-html="highlightMessage(log.message)" />
          <button
            type="button"
            class="log-copy-btn"
            title="复制这条日志"
            @click="copyLog(log)"
          >
            <v-icon size="13">mdi-content-copy</v-icon>
          </button>
        </div>
        <div v-if="!filteredLogs.length" class="log-empty">
          <v-icon size="34" color="medium-emphasis">mdi-text-box-search-outline</v-icon>
          <div class="text-caption muted mt-2">
            {{ logs.length ? '没有匹配当前筛选条件的日志' : '暂无日志' }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { formatDateTimeMs, formatTimeOnlyMs } from '@/utils/time'

interface LogItem {
  time?: number
  level?: string
  logger?: string
  message?: string
}

const ui = useUiStore()
const logs = ref<LogItem[]>([])
const connected = ref(false)
const paused = ref(false)
const loading = ref(false)
const levelFilter = ref('ALL')
const loggerFilter = ref('ALL')
const keyword = ref('')
let source: EventSource | null = null

const levelFilterOrder = ['DEBUG', 'INFO', 'WARNING', 'ERROR']
const levelLabels: Record<string, string> = {
  DEBUG: 'DEBUG',
  INFO: 'INFO',
  WARNING: 'WARNING',
  ERROR: 'ERROR / CRITICAL',
}

function normalizeLevel(level?: string): string {
  const upper = String(level || 'INFO').toUpperCase()
  if (upper === 'WARN') return 'WARNING'
  if (upper === 'CRITICAL' || upper === 'FATAL') return 'ERROR'
  return upper
}

const counts = computed<Record<string, number>>(() => {
  const result: Record<string, number> = {
    ALL: logs.value.length,
    DEBUG: 0,
    INFO: 0,
    WARNING: 0,
    ERROR: 0,
  }
  for (const log of logs.value) {
    const level = normalizeLevel(log.level)
    if (level in result) result[level] += 1
    else result.INFO += 1
  }
  return result
})

const levelChips = computed(() => {
  const all = {
    value: 'ALL',
    label: '全部',
    count: counts.value.ALL,
  }
  const rest = levelFilterOrder.map((value) => ({
    value,
    label: levelLabels[value] || value,
    count: counts.value[value] || 0,
  }))
  return [all, ...rest]
})

const loggerOptions = computed(() => {
  const set = new Set<string>()
  for (const log of logs.value) {
    const name = shortenLogger(log.logger)
    if (name) set.add(name)
  }
  return [
    { title: '全部来源', value: 'ALL' },
    ...Array.from(set)
      .sort()
      .map((name) => ({ title: name, value: name })),
  ]
})

const filteredLogs = computed(() => {
  const q = (keyword.value || '').trim().toLowerCase()
  return logs.value.filter((log) => {
    const level = normalizeLevel(log.level)
    if (levelFilter.value !== 'ALL' && level !== levelFilter.value) return false
    if (loggerFilter.value !== 'ALL' && shortenLogger(log.logger) !== loggerFilter.value) {
      return false
    }
    if (q) {
      const text = `${log.logger || ''} ${log.message || ''}`.toLowerCase()
      if (!text.includes(q)) return false
    }
    return true
  })
})

function shortenLogger(name?: string): string {
  if (!name) return ''
  return name.replace(/^alice_agent\./, '').replace(/^alice_agent$/, 'app')
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function highlightMessage(message?: string): string {
  const raw = String(message || '')
  const q = (keyword.value || '').trim()
  if (!q) return escapeHtml(raw)
  const escaped = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const re = new RegExp(escaped, 'gi')
  let out = ''
  let last = 0
  for (const match of raw.matchAll(re)) {
    const index = match.index ?? 0
    out += escapeHtml(raw.slice(last, index))
    out += `<mark class="log-highlight">${escapeHtml(match[0])}</mark>`
    last = index + match[0].length
  }
  out += escapeHtml(raw.slice(last))
  return out
}

async function loadHistory() {
  loading.value = true
  try {
    const recent = await apiGet<LogItem[]>('/logs', { limit: 300 })
    logs.value = recent.slice().reverse()
  } catch {
    // ignore background load errors
  } finally {
    loading.value = false
  }
}

function clearLogs() {
  logs.value = []
  levelFilter.value = 'ALL'
  loggerFilter.value = 'ALL'
}

async function copyLog(log: LogItem) {
  const line = `[${formatDateTimeMs(log.time)}] [${normalizeLevel(log.level)}] ${
    log.logger || ''
  } ${log.message || ''}`
  try {
    await navigator.clipboard.writeText(line)
    ui.notify('已复制日志')
  } catch {
    ui.notify('复制失败', 'error')
  }
}

onMounted(async () => {
  await loadHistory()
  source = new EventSource('/api/v1/stream/events')
  source.onopen = () => (connected.value = true)
  source.onerror = () => (connected.value = false)
  source.onmessage = (msg) => {
    try {
      const payload = JSON.parse(msg.data)
      if (payload.topic === 'log' && !paused.value) {
        logs.value.unshift(payload.data)
        if (logs.value.length > 800) logs.value.pop()
      }
    } catch {
      // ignore heartbeat / malformed frames
    }
  }
})

onUnmounted(() => source?.close())
</script>

<style scoped>
.logs-toolbar-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 14px 16px;
  margin-bottom: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.logs-level-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.level-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border: 1px solid var(--alice-border);
  border-radius: 999px;
  background: transparent;
  color: var(--alice-subtle);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease, color 0.15s ease;
}
.level-chip:hover {
  border-color: rgba(var(--v-theme-primary), 0.35);
}
.level-chip.is-active {
  border-color: rgba(var(--v-theme-primary), 0.45);
  background: rgba(var(--v-theme-primary), 0.09);
  color: rgb(var(--v-theme-on-surface));
}
.level-chip-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: rgba(var(--v-theme-on-surface), 0.3);
}
.level-chip--info .level-chip-dot {
  background: rgb(var(--v-theme-primary));
}
.level-chip--debug .level-chip-dot {
  background: rgb(var(--v-theme-secondary));
}
.level-chip--warning .level-chip-dot {
  background: rgb(var(--v-theme-warning));
}
.level-chip--error .level-chip-dot {
  background: rgb(var(--v-theme-error));
}
.level-chip-count {
  min-width: 16px;
  text-align: center;
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  opacity: 0.75;
}
.logs-filter-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.logs-filter-row :deep(.v-field) {
  border-radius: 10px;
  font-size: 12px;
}
.live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--alice-subtle);
  margin-right: 6px;
  display: inline-block;
}
.live-dot.is-live {
  background: rgb(var(--v-theme-success));
  box-shadow: 0 0 0 3px rgba(var(--v-theme-success), 0.18);
  animation: log-live-pulse 1.8s ease-in-out infinite;
}
@keyframes log-live-pulse {
  0%,
  100% {
    opacity: 0.55;
  }
  50% {
    opacity: 1;
  }
}
.log-panel {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.log-table-head {
  display: grid;
  grid-template-columns: 110px 86px 170px minmax(0, 1fr) 30px;
  gap: 10px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--alice-border);
  background: rgba(var(--v-theme-on-surface), 0.025);
  color: var(--alice-subtle);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}
.log-viewer {
  max-height: calc(100vh - var(--alice-toolbar-height) - 265px);
  min-height: 260px;
  overflow: auto;
  font-size: 12px;
  background: rgb(var(--v-theme-surface));
}
.log-line {
  display: grid;
  grid-template-columns: 110px 86px 170px minmax(0, 1fr) 30px;
  gap: 10px;
  padding: 7px 14px;
  border-left: 3px solid transparent;
  border-bottom: 1px solid var(--alice-border);
  align-items: start;
  line-height: 1.55;
  transition: background-color 0.12s ease;
}
.log-line:hover {
  background: rgba(var(--v-theme-primary), 0.035);
}
.log-line:last-child {
  border-bottom: none;
}
.log-time {
  color: var(--alice-subtle);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.level-tag {
  justify-self: start;
  padding: 1px 6px;
  border-radius: 5px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.02em;
  white-space: nowrap;
}
.log-logger {
  color: rgb(var(--v-theme-secondary));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
}
.log-message {
  white-space: pre-wrap;
  word-break: break-word;
  min-width: 0;
  color: rgba(var(--v-theme-on-surface), 0.86);
}
.log-message :deep(.log-highlight) {
  padding: 0 2px;
  border-radius: 3px;
  background: rgba(var(--v-theme-warning), 0.3);
  color: rgb(var(--v-theme-on-surface));
}
.log-copy-btn {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--alice-subtle);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.12s ease, background-color 0.12s ease;
}
.log-line:hover .log-copy-btn,
.log-copy-btn:focus-visible {
  opacity: 1;
}
.log-copy-btn:hover {
  background: rgba(var(--v-theme-primary), 0.1);
  color: rgb(var(--v-theme-primary));
}
.log-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 56px 16px;
}
.level-debug {
  color: var(--alice-muted);
}
.level-debug .level-tag {
  background: rgba(var(--v-theme-on-surface), 0.08);
  color: var(--alice-muted);
}
.level-info .level-tag {
  background: rgba(var(--v-theme-primary), 0.14);
  color: rgb(var(--v-theme-primary));
}
.level-info {
  border-left-color: rgba(var(--v-theme-primary), 0.55);
}
.level-warning {
  background: rgba(var(--v-theme-warning), 0.07);
  border-left-color: rgb(var(--v-theme-warning));
}
.level-warning .level-tag {
  background: rgba(var(--v-theme-warning), 0.24);
  color: rgb(var(--v-theme-on-surface));
}
.level-error {
  background: rgba(var(--v-theme-error), 0.06);
  border-left-color: rgb(var(--v-theme-error));
}
.level-error .level-tag {
  background: rgba(var(--v-theme-error), 0.2);
  color: rgb(var(--v-theme-error));
}
.level-error .log-message {
  color: rgb(var(--v-theme-error));
}
@media (max-width: 900px) {
  .log-table-head {
    display: none;
  }
  .log-line {
    grid-template-columns: 95px 76px minmax(0, 1fr);
  }
  .log-logger {
    display: none;
  }
  .log-copy-btn {
    display: none;
  }
}
</style>
