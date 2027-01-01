<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">Trace</h2>
        <div class="page-subtitle">
          一次请求的完整执行时间线：接收 → 上下文 → 工具调用 → 首字输出 → 发送回复
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
      </div>
    </div>

    <div class="trace-workspace">
      <aside class="trace-list-panel">
        <div class="trace-list-toolbar">
          <v-text-field
            v-model="search"
            placeholder="搜索会话、消息、模型或 Trace ID"
            prepend-inner-icon="mdi-magnify"
            density="compact"
            variant="outlined"
            hide-details
            clearable
          />
        </div>
        <div class="trace-list-body">
          <button
            v-for="trace in filteredTraces"
            :key="trace.trace_id"
            type="button"
            class="trace-list-item"
            :class="{ 'is-selected': selectedId === trace.trace_id }"
            @click="openTrace(trace.trace_id)"
          >
            <div class="trace-item-top">
              <span class="trace-item-title">
                {{ trace.alias || trace.umo || `${trace.trace_id.slice(0, 12)}…` }}
              </span>
              <v-chip
                size="x-small"
                :color="statusColor(trace.status)"
                variant="tonal"
                class="flex-shrink-0"
              >
                {{ statusLabel(trace.status) }}
              </v-chip>
            </div>
            <div class="trace-item-message">
              {{ trace.message || '（无文本消息）' }}
            </div>
            <div class="trace-item-meta">
              <span>{{ formatDateTime(trace.started_at) }}</span>
              <span class="meta-dot" />
              <span>{{ formatMs(trace.duration_ms) }}</span>
              <template v-if="trace.tool_calls">
                <span class="meta-dot" />
                <span>工具 {{ trace.tool_calls }}</span>
              </template>
              <template v-if="trace.ttft_ms">
                <span class="meta-dot" />
                <span>首字 {{ formatMs(trace.ttft_ms) }}</span>
              </template>
            </div>
            <div class="trace-item-id mono">{{ trace.trace_id }}</div>
          </button>
          <div v-if="!filteredTraces.length" class="trace-list-empty">
            <v-icon size="32" color="medium-emphasis">mdi-chart-timeline-variant</v-icon>
            <div class="text-caption muted mt-2">
              {{ traces.length ? '没有匹配的 Trace' : '暂无 Trace 记录' }}
            </div>
          </div>
        </div>
      </aside>

      <main class="trace-detail-panel">
        <div v-if="!selectedTrace" class="trace-detail-empty">
          <div class="trace-detail-empty-icon">
            <v-icon size="26" color="primary">mdi-chart-timeline-variant</v-icon>
          </div>
          <div class="font-weight-medium mt-3">选择左侧一条 Trace</div>
          <div class="text-caption muted mt-1">查看执行指标、工具调用与完整事件时间线</div>
        </div>

        <template v-else>
          <div class="trace-detail-head">
            <div style="min-width: 0">
              <div class="trace-detail-title">执行详情</div>
              <div class="trace-detail-sub mono">{{ selectedTrace.trace_id }}</div>
            </div>
            <div class="d-flex align-center ga-2">
              <v-chip
                size="small"
                :color="statusColor(selectedTrace.status)"
                variant="tonal"
              >
                {{ statusLabel(selectedTrace.status) }}
              </v-chip>
              <v-btn
                size="small"
                variant="text"
                icon="mdi-refresh"
                :loading="detailLoading"
                title="刷新详情"
                @click="openTrace(selectedTrace.trace_id)"
              />
            </div>
          </div>

          <div class="trace-detail-body">
            <v-alert
              v-if="traceError"
              type="error"
              variant="tonal"
              density="compact"
              class="mb-4"
            >
              {{ traceError }}
            </v-alert>

            <div v-if="selectedTrace.message || selectedTrace.umo" class="trace-message-card">
              <div class="trace-message-label">
                <v-icon size="14">mdi-message-text-outline</v-icon>
                用户消息
              </div>
              <div class="trace-message-text">
                {{ selectedTrace.message || '（无文本消息）' }}
              </div>
              <div class="trace-message-meta">
                <span v-if="selectedTrace.alias" class="trace-message-alias">
                  {{ selectedTrace.alias }}
                </span>
                <span v-if="selectedTrace.umo" class="mono">{{ selectedTrace.umo }}</span>
                <span v-if="selectedTrace.model" class="meta-dot" />
                <span v-if="selectedTrace.model" class="mono">{{ selectedTrace.model }}</span>
                <template v-if="traceMeta.profile">
                  <span class="meta-dot" />
                  <span class="trace-profile-chip">人格配置: {{ traceMeta.profile }}</span>
                </template>
              </div>
            </div>

            <div class="trace-metrics-grid">
              <div class="trace-metric-card">
                <div class="trace-metric-label">首字耗时</div>
                <div class="trace-metric-value">{{ formatMs(traceMeta.ttft_ms) }}</div>
              </div>
              <div class="trace-metric-card">
                <div class="trace-metric-label">总耗时</div>
                <div class="trace-metric-value">{{ formatMs(traceMeta.duration_ms) }}</div>
              </div>
              <div class="trace-metric-card">
                <div class="trace-metric-label">Tokens（输入 / 输出）</div>
                <div class="trace-metric-value mono">
                  {{ traceMeta.prompt_tokens }} / {{ traceMeta.completion_tokens }}
                </div>
              </div>
              <div class="trace-metric-card">
                <div class="trace-metric-label">工具调用</div>
                <div class="trace-metric-value">{{ selectedToolCalls.length }} 次</div>
              </div>
            </div>

            <section
              v-if="selectedToolCalls.length"
              class="trace-detail-section"
            >
              <div class="trace-section-title">
                <v-icon size="16">mdi-wrench-outline</v-icon>
                工具调用链
                <v-chip size="x-small" variant="tonal">{{ selectedToolCalls.length }}</v-chip>
              </div>
              <div v-for="call in selectedToolCalls" :key="call.id" class="tool-call-card">
                <div class="tool-call-head">
                  <span class="mono font-weight-semibold">{{ call.name }}</span>
                  <v-chip
                    v-if="call.hasResult"
                    size="x-small"
                    :color="call.isError ? 'error' : 'success'"
                    variant="tonal"
                  >
                    {{ call.isError ? '失败' : '成功' }}
                  </v-chip>
                  <v-chip v-else size="x-small" variant="tonal">执行中</v-chip>
                </div>
                <div class="tool-block">
                  <div class="tool-block-label">参数</div>
                  <JsonBlock :value="call.arguments" :max-height="160" />
                </div>
                <div v-if="call.hasResult" class="tool-result-line">
                  <v-icon size="13" :color="call.isError ? 'error' : 'success'">
                    {{ call.isError ? 'mdi-alert-circle-outline' : 'mdi-check-circle-outline' }}
                  </v-icon>
                  返回 {{ call.chars }} 字符
                </div>
              </div>
            </section>

            <section class="trace-detail-section">
              <div class="trace-section-title">
                <v-icon size="16">mdi-chart-timeline-variant</v-icon>
                执行时间线
                <v-chip size="x-small" variant="tonal">{{ events.length }} 事件</v-chip>
              </div>
              <v-skeleton-loader v-if="detailLoading" type="list-item-two-line@4" />
              <div v-else class="timeline">
                <div
                  v-for="ev in events"
                  :key="ev.id"
                  class="timeline-item"
                  :class="{ 'is-clickable': hasEventDetails(ev) }"
                  @click="toggleEvent(ev)"
                >
                  <div class="timeline-dot" :class="eventColor(ev)" />
                  <div class="timeline-content">
                    <div class="d-flex justify-space-between align-center ga-2">
                      <div class="d-flex align-center ga-2" style="min-width: 0">
                        <v-icon size="15" color="medium-emphasis">{{ eventIcon(ev) }}</v-icon>
                        <span class="font-weight-medium timeline-title">{{ eventTitle(ev) }}</span>
                      </div>
                      <span class="text-caption muted" style="white-space: nowrap">
                        +{{ relativeMs(ev) }} ms
                      </span>
                    </div>
                    <div v-if="eventSummary(ev)" class="timeline-summary">
                      {{ eventSummary(ev) }}
                    </div>
                    <JsonBlock
                      v-if="expandedEventId === ev.id"
                      :value="ev.data"
                      :max-height="240"
                      class="timeline-json"
                    />
                  </div>
                </div>
                <div v-if="!events.length" class="trace-muted-box">暂无 Trace 事件</div>
              </div>
            </section>
          </div>
        </template>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import JsonBlock from '@/components/common/JsonBlock.vue'
import { formatDateTime } from '@/utils/time'

interface TraceSummary {
  trace_id: string
  started_at: number
  ended_at: number
  events: number
  umo?: string
  alias?: string
  message?: string
  model?: string
  status?: string
  ttft_ms?: number
  duration_ms?: number
  reply_chars?: number
  tool_calls?: number
  error?: string
}

interface TraceEvent {
  id: number
  trace_id: string
  ts: number
  event: string
  data: Record<string, any>
}

interface ToolCallInfo {
  id: string
  name: string
  arguments: string
  hasResult: boolean
  isError: boolean
  chars: number
}

const traces = ref<TraceSummary[]>([])
const events = ref<TraceEvent[]>([])
const selectedId = ref('')
const search = ref('')
const loading = ref(false)
const detailLoading = ref(false)
const traceError = ref('')
const expandedEventId = ref<number | null>(null)

const selectedTrace = computed(
  () => traces.value.find((trace) => trace.trace_id === selectedId.value) || null,
)

const filteredTraces = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return traces.value
  return traces.value.filter((trace) =>
    `${trace.trace_id} ${trace.umo || ''} ${trace.alias || ''} ${trace.message || ''} ${
      trace.model || ''
    }`
      .toLowerCase()
      .includes(q),
  )
})

const baseTs = computed(() => (events.value.length ? events.value[0].ts : 0))

const traceMeta = computed(() => {
  const start = events.value.find((e) => e.event === 'agent_start')?.data || {}
  const routed = events.value.find((e) => e.event === 'profile_routed')?.data || {}
  const end = events.value.find((e) => e.event === 'agent_end')?.data || {}
  const first = events.value.find((e) => e.event === 'first_token')?.data || {}
  const pipelineEnd = events.value.find((e) => e.event === 'pipeline_end')?.data || {}
  const usage = (end.usage || {}) as Record<string, any>
  return {
    model: start.model || selectedTrace.value?.model || '',
    profile:
      start.profile_name ||
      start.profile_id ||
      routed.profile_name ||
      routed.profile_id ||
      '',
    ttft_ms: first.ttft_ms ?? end.ttft_ms ?? selectedTrace.value?.ttft_ms ?? 0,
    duration_ms:
      end.duration_ms ??
      pipelineEnd.duration_ms ??
      selectedTrace.value?.duration_ms ??
      0,
    prompt_tokens: usage.prompt_tokens ?? 0,
    completion_tokens: usage.completion_tokens ?? 0,
  }
})

const selectedToolCalls = computed<ToolCallInfo[]>(() => {
  const calls: ToolCallInfo[] = []
  const byId: Record<string, ToolCallInfo> = {}
  for (const ev of events.value) {
    if (ev.event === 'agent_tool_call') {
      const id = String(ev.data.id || `call_${calls.length}`)
      const call: ToolCallInfo = {
        id,
        name: String(ev.data.tool || ev.data.name || 'unknown'),
        arguments: String(ev.data.arguments ?? ''),
        hasResult: false,
        isError: false,
        chars: 0,
      }
      calls.push(call)
      byId[id] = call
    } else if (ev.event === 'agent_tool_result') {
      const id = String(ev.data.id || '')
      const call = byId[id]
      if (call) {
        call.hasResult = true
        call.isError = Boolean(ev.data.is_error)
        call.chars = Number(ev.data.chars || 0)
      }
    }
  }
  return calls
})

function statusColor(status?: string) {
  if (status === 'completed') return 'success'
  if (status === 'stopped') return 'warning'
  if (status === 'error') return 'error'
  return 'default'
}

function statusLabel(status?: string) {
  if (status === 'completed') return '完成'
  if (status === 'stopped') return '已停止'
  if (status === 'error') return '失败'
  return status || '未知'
}

function formatMs(value?: number | null) {
  if (!value) return '0 ms'
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`
}

function relativeMs(ev: TraceEvent) {
  return Math.max(0, Math.round((ev.ts - baseTs.value) * 1000))
}

function hasEventDetails(ev: TraceEvent) {
  return Boolean(ev.data && Object.keys(ev.data).length)
}

function toggleEvent(ev: TraceEvent) {
  if (!hasEventDetails(ev)) return
  expandedEventId.value = expandedEventId.value === ev.id ? null : ev.id
}

function eventTitle(ev: TraceEvent) {
  const map: Record<string, string> = {
    agent_start: '开始处理',
    prompt_built: '构建上下文',
    reasoning_start: '模型思考',
    first_token: '首字输出',
    agent_step: 'Agent 步骤',
    agent_tool_call: '调用工具',
    agent_tool_result: '工具返回',
    attachment: '生成附件',
    agent_end: '模型完成',
    response_sent: '发送回复',
    stream_stats: '流式统计',
    pipeline_end: '处理结束',
    compaction_start: '上下文压缩',
    compaction_end: '压缩完成',
    compaction_error: '压缩失败',
    prompt_template_expanded: '展开 Prompt 模板',
    overflow_recovery_start: '上下文溢出恢复',
    overflow_recovery_end: '溢出恢复完成',
    tool_blocked: '工具调用被拦截',
    agent_error: '执行错误',
    pipeline_error: '流水线错误',
    whitelist_rejected: '白名单拦截',
    rate_limited: '触发限流',
    profile_routed: '人格与路由匹配',
    content_safety_blocked: '内容安全拦截',
    content_safety_flagged: '内容安全告警',
    content_safety_error: '内容安全审核异常',
  }
  return map[ev.event] || ev.event
}

function eventIcon(ev: TraceEvent) {
  if (ev.event === 'agent_start') return 'mdi-play-circle-outline'
  if (ev.event === 'prompt_built') return 'mdi-text-box-check-outline'
  if (ev.event === 'reasoning_start') return 'mdi-head-lightbulb-outline'
  if (ev.event === 'first_token') return 'mdi-lightning-bolt-outline'
  if (ev.event === 'agent_step') return 'mdi-repeat'
  if (ev.event === 'agent_tool_call') return 'mdi-wrench-outline'
  if (ev.event === 'agent_tool_result') return 'mdi-call-received'
  if (ev.event === 'attachment') return 'mdi-paperclip'
  if (ev.event === 'agent_end') return 'mdi-flag-checkered'
  if (ev.event === 'response_sent') return 'mdi-send-outline'
  if (ev.event === 'stream_stats') return 'mdi-chart-timeline-variant'
  if (ev.event === 'pipeline_end') return 'mdi-check-network-outline'
  if (ev.event === 'prompt_template_expanded') return 'mdi-text-box-check-outline'
  if (ev.event === 'tool_blocked') return 'mdi-shield-alert-outline'
  if (ev.event.startsWith('overflow_recovery')) return 'mdi-lifebuoy'
  if (ev.event.includes('error')) return 'mdi-alert-circle-outline'
  if (ev.event === 'rate_limited') return 'mdi-speedometer'
  if (ev.event === 'profile_routed') return 'mdi-account-switch-outline'
  if (ev.event === 'content_safety_blocked') return 'mdi-shield-alert-outline'
  if (ev.event === 'content_safety_flagged') return 'mdi-shield-alert-outline'
  if (ev.event === 'content_safety_error') return 'mdi-alert-circle-outline'
  return 'mdi-circle-small'
}

function eventColor(ev: TraceEvent) {
  if (
    ev.event === 'tool_blocked' ||
    ev.event === 'content_safety_blocked' ||
    ev.event.includes('error')
  )
    return 'is-error'
  if (ev.event.startsWith('overflow_recovery')) return 'is-warning'
  if (ev.event === 'prompt_template_expanded' || ev.event === 'profile_routed') return 'is-primary'
  if (
    ev.event === 'rate_limited' ||
    ev.event === 'whitelist_rejected' ||
    ev.event === 'content_safety_flagged'
  )
    return 'is-warning'
  if (ev.event === 'agent_tool_call' || ev.event === 'agent_step') return 'is-primary'
  if (ev.event === 'agent_tool_result' || ev.event === 'agent_end') return 'is-success'
  if (ev.event === 'first_token') return 'is-warning'
  return ''
}

function eventSummary(ev: TraceEvent) {
  const d = ev.data || {}
  switch (ev.event) {
    case 'profile_routed':
      if (!d.matched) return '未命中人格配置，使用全局/机器人配置'
      return `命中 ${d.profile_name || d.profile_id}${d.rule_id ? ` · 规则 ${d.rule_id}` : ''}`
    case 'content_safety_blocked':
    case 'content_safety_flagged':
      return `${d.category || d.source || '规则'} · ${d.reason || ''}`
    case 'content_safety_error':
      return String(d.error || '审核模型调用失败')
    case 'agent_start':
      return `模型 ${d.model || '-'}${d.profile_name ? ` · Profile ${d.profile_name}` : ''}`
    case 'prompt_built':
      return `${d.estimated_tokens ?? '-'} tokens · ${d.history_messages ?? 0} 条历史 · ${
        d.context_files?.length ?? 0
      } 个上下文文件 · ${d.tools?.length ?? 0} 个工具`
    case 'reasoning_start':
      return '模型开始思考'
    case 'first_token':
      return `首字耗时 ${Math.round(Number(d.ttft_ms || 0))} ms`
    case 'agent_step':
      return `第 ${d.step} 步${d.tool_calls?.length ? ` · ${d.tool_calls.join(', ')}` : ''}`
    case 'agent_tool_call':
      return String(d.tool || d.name || '')
    case 'agent_tool_result':
      return `${d.is_error ? '失败' : '成功'} · ${d.chars ?? 0} 字符`
    case 'attachment':
      return `${d.count ?? 0} 个附件 · 图片 ${d.images ?? 0} · 文件 ${d.files ?? 0} · 卡片 ${
        d.cards ?? 0
      }`
    case 'agent_end':
      return `总耗时 ${d.duration_ms ?? 0} ms · 回复 ${d.reply_chars ?? 0} 字符`
    case 'response_sent':
      return `${d.streaming ? '流式' : '非流式'} · ${d.chars ?? 0} 字符${
        d.send_duration_ms ? ` · 发送 ${d.send_duration_ms} ms` : ''
      }`
    case 'stream_stats':
      return `frames ${d.frames ?? 0} · final ${d.final_sent ? 'true' : 'false'}${
        d.images ? ` · 图片 ${d.images}` : ''
      }${d.files ? ` · 文件 ${d.files}` : ''}${d.cards ? ` · 卡片 ${d.cards}` : ''}`
    case 'pipeline_end':
      return `状态 ${d.status || '-'}${d.duration_ms ? ` · ${d.duration_ms} ms` : ''}`
    case 'compaction_start':
      return `${d.messages ?? 0} 条消息 · ${d.tokens_before ?? 0} tokens`
    case 'compaction_end':
      return `摘要 ${d.summary_chars ?? 0} 字符`
    case 'rate_limited':
    case 'whitelist_rejected':
      return String(d.umo || d.sender || '')
    case 'prompt_template_expanded':
      return `/${d.name || '-'} · 展开 ${d.expanded_chars ?? 0} 字符`
    case 'overflow_recovery_start':
      return `历史 ${d.history_messages ?? 0} 条 · 触发上下文溢出恢复`
    case 'overflow_recovery_end':
      return `摘要 ${d.summary_chars ?? 0} 字符 · 保留 ${d.kept_messages ?? 0} 条`
    case 'tool_blocked':
      return `${d.tool || '-'} · ${d.reason || 'blocked'}`
    case 'compaction_error':
    case 'agent_error':
    case 'pipeline_error':
      return String(d.error || '')
    default:
      return ''
  }
}

async function load() {
  loading.value = true
  try {
    traces.value = await apiGet<TraceSummary[]>('/traces', { limit: 50 })
    if (selectedId.value && !selectedTrace.value) {
      selectedId.value = ''
      events.value = []
    }
  } finally {
    loading.value = false
  }
}

async function openTrace(traceId: string) {
  selectedId.value = traceId
  detailLoading.value = true
  traceError.value = ''
  expandedEventId.value = null
  try {
    events.value = await apiGet<TraceEvent[]>(`/traces/${traceId}`)
  } catch (err) {
    events.value = []
    traceError.value = err instanceof Error ? err.message : String(err)
  } finally {
    detailLoading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.trace-workspace {
  display: grid;
  grid-template-columns: 340px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

/* ---------------- Trace list ---------------- */
.trace-list-panel {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  overflow: hidden;
  position: sticky;
  top: calc(var(--alice-toolbar-height) + 16px);
  max-height: calc(100vh - var(--alice-toolbar-height) - 120px);
  display: flex;
  flex-direction: column;
}
.trace-list-toolbar {
  padding: 12px 12px 10px;
  border-bottom: 1px solid var(--alice-border);
}
.trace-list-toolbar :deep(.v-field) {
  border-radius: 12px;
}
.trace-list-body {
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.trace-list-item {
  width: 100%;
  text-align: left;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: 12px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}
.trace-list-item:hover {
  background: rgba(var(--v-theme-primary), 0.05);
}
.trace-list-item.is-selected {
  background: rgba(var(--v-theme-primary), 0.09);
  border-color: rgba(var(--v-theme-primary), 0.28);
}
.trace-item-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.trace-item-title {
  font-weight: 600;
  font-size: 12.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.trace-item-message {
  margin-top: 4px;
  font-size: 12px;
  color: rgba(var(--v-theme-on-surface), 0.76);
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.trace-item-meta {
  margin-top: 6px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.trace-item-id {
  margin-top: 4px;
  color: var(--alice-subtle);
  font-size: 9.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0.75;
}
.meta-dot {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.5;
  flex-shrink: 0;
}
.trace-list-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 40px 12px;
}

/* ---------------- Trace detail ---------------- */
.trace-detail-panel {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  min-height: calc(100vh - var(--alice-toolbar-height) - 120px);
  overflow: hidden;
}
.trace-detail-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 80px 24px;
}
.trace-detail-empty-icon {
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border-radius: 18px;
  background: var(--alice-soft);
}
.trace-detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px 12px;
  border-bottom: 1px solid var(--alice-border);
}
.trace-detail-title {
  font-size: 0.98rem;
  font-weight: 600;
}
.trace-detail-sub {
  margin-top: 2px;
  color: var(--alice-subtle);
  font-size: 10.5px;
  word-break: break-all;
}
.trace-detail-body {
  padding: 16px 18px 22px;
}
.trace-message-card {
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
  background: rgba(var(--v-theme-primary), 0.04);
  margin-bottom: 14px;
}
.trace-message-label {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--alice-subtle);
  font-size: 10.5px;
  margin-bottom: 4px;
}
.trace-message-text {
  font-size: 13px;
  line-height: 1.55;
  word-break: break-word;
  white-space: pre-wrap;
}
.trace-message-meta {
  margin-top: 8px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.trace-message-alias {
  color: rgb(var(--v-theme-primary));
  font-weight: 600;
}
.trace-metrics-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 18px;
}
.trace-metric-card {
  padding: 11px 12px;
  border-radius: 14px;
  background: rgba(var(--v-theme-on-surface), 0.035);
  border: 1px solid transparent;
  min-width: 0;
}
.trace-metric-label {
  color: var(--alice-subtle);
  font-size: 10.5px;
  margin-bottom: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.trace-metric-value {
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.trace-detail-section {
  margin-bottom: 20px;
}
.trace-detail-section:last-child {
  margin-bottom: 0;
}
.trace-section-title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 10px;
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(var(--v-theme-on-surface), 0.84);
}

/* tool calls */
.tool-call-card {
  margin-bottom: 10px;
  padding: 10px 12px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
  background: rgb(var(--v-theme-surface));
}
.tool-call-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12.5px;
}
.tool-block {
  margin-top: 8px;
}
.tool-block-label {
  margin-bottom: 4px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.tool-result-line {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-top: 8px;
  color: var(--alice-subtle);
  font-size: 11px;
}

/* timeline */
.timeline {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.timeline-item {
  display: flex;
  gap: 10px;
  padding: 8px 8px 10px;
  border-radius: 10px;
  transition: background-color 0.14s ease;
}
.timeline-item.is-clickable {
  cursor: pointer;
}
.timeline-item.is-clickable:hover {
  background: rgba(var(--v-theme-primary), 0.045);
}
.timeline-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: rgba(var(--v-theme-on-surface), 0.3);
  margin-top: 6px;
  flex-shrink: 0;
}
.timeline-dot.is-primary {
  background: rgb(var(--v-theme-primary));
}
.timeline-dot.is-success {
  background: rgb(var(--v-theme-success));
}
.timeline-dot.is-warning {
  background: rgb(var(--v-theme-warning));
}
.timeline-dot.is-error {
  background: rgb(var(--v-theme-error));
}
.timeline-content {
  flex: 1;
  min-width: 0;
}
.timeline-title {
  font-size: 12.5px;
}
.timeline-summary {
  margin-top: 2px;
  color: var(--alice-subtle);
  font-size: 11.5px;
  line-height: 1.45;
  word-break: break-word;
}
.timeline-json {
  margin: 8px 0 0;
}
.trace-muted-box {
  padding: 12px 14px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.03);
  color: var(--alice-subtle);
  font-size: 12px;
}

@media (max-width: 1180px) {
  .trace-workspace {
    grid-template-columns: 1fr;
  }
  .trace-list-panel {
    position: static;
    max-height: 420px;
  }
  .trace-metrics-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.trace-profile-chip {
  color: rgb(var(--v-theme-primary));
  font-weight: 550;
}
</style>
