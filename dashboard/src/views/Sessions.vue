<template>
  <div v-if="!activeSessionId">
    <div class="page-header">
      <div>
        <h2 class="page-title">会话</h2>
        <div class="page-subtitle">查看会话历史；进入详情后以 IM 版聊形式浏览，并查看每轮思考 / 工具调用链</div>
      </div>
      <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="loadSessions">
        刷新
      </v-btn>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <v-card class="section-card">
      <div class="pa-4 pb-0">
        <v-text-field
          v-model="sessionSearch"
          placeholder="搜索会话 ID、平台、机器人或 UMO"
          prepend-inner-icon="mdi-magnify"
          hide-details
          clearable
          style="max-width: 380px"
        />
      </div>
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>会话 / 别名</th>
            <th>平台</th>
            <th>机器人</th>
            <th>更新时间</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="group in filteredSessions" :key="group.session.umo || group.session.id">
            <td>
              <div class="session-alias-cell">
                <div class="session-alias-line">
                  <span class="session-alias" :class="{ 'is-empty': !group.session.alias }">
                    {{ group.session.alias || '未设置别名' }}
                  </span>
                  <v-chip v-if="group.count > 1" size="x-small" variant="tonal" color="primary">
                    {{ group.count }} 个分支
                  </v-chip>
                  <v-btn
                    size="x-small"
                    variant="text"
                    icon="mdi-tag-outline"
                    title="设置别名"
                    @click="openAliasDialog(group.session.umo, group.session.alias || '')"
                  />
                </div>
                <div class="mono text-caption muted session-umo">{{ group.session.umo }}</div>
              </div>
            </td>
            <td>
              <v-chip
                v-if="group.session.platform === 'subagent'"
                size="small"
                color="secondary"
                variant="tonal"
              >
                子代理
              </v-chip>
              <span v-else>{{ group.session.platform }}</span>
            </td>
            <td class="mono">{{ group.session.adapter_id }}</td>
            <td>{{ formatDateTime(group.session.updated_at) }}</td>
            <td class="text-right">
              <div class="table-actions">
                <v-btn
                  size="small"
                  variant="tonal"
                  color="primary"
                  prepend-icon="mdi-chat-outline"
                  @click="openSession(group.session.id)"
                >
                  进入
                </v-btn>
                <v-btn
                  size="small"
                  variant="tonal"
                  color="error"
                  prepend-icon="mdi-delete-outline"
                  @click="askDeleteGroup(group)"
                >
                  删除
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!filteredSessions.length">
            <td colspan="5" class="text-center muted py-8">
              {{ sessions.length ? '没有匹配的会话' : '暂无会话' }}
            </td>
          </tr>
        </tbody>
      </v-table>
    </v-card>
  </div>

  <div v-else class="chat-workspace">
    <div class="chat-header-card">
      <div class="d-flex align-center ga-3" style="min-width: 0">
        <v-btn icon variant="text" size="small" title="返回会话列表" @click="backToList">
          <v-icon>mdi-arrow-left</v-icon>
        </v-btn>
        <div class="chat-avatar chat-avatar--assistant">
          <v-icon size="20" color="white">mdi-robot-happy-outline</v-icon>
        </div>
        <div style="min-width: 0">
          <div class="d-flex align-center ga-2">
            <div class="chat-session-title">
              {{ detail?.session?.alias || detail?.session?.title || detail?.session?.umo || activeSessionId }}
            </div>
            <v-btn
              v-if="detail?.session?.umo"
              size="x-small"
              variant="text"
              icon="mdi-tag-outline"
              title="设置别名"
              @click="openAliasDialog(detail.session.umo, detail.session.alias || '')"
            />
          </div>
          <div class="chat-session-meta">
            <v-chip size="x-small" variant="tonal">{{ detail?.session?.platform }}</v-chip>
            <span class="mono">{{ detail?.session?.adapter_id }}</span>
            <span class="mono chat-umo">{{ detail?.session?.umo }}</span>
          </div>
        </div>
      </div>
      <div class="d-flex ga-2 align-center">
        <v-menu offset="6" location="bottom end">
          <template #activator="{ props }">
            <v-btn v-bind="props" size="small" variant="tonal" prepend-icon="mdi-download-outline">
              导出
            </v-btn>
          </template>
          <v-list density="compact">
            <v-list-item title="导出 JSONL" @click="exportSession('jsonl')" />
            <v-list-item title="导出 HTML" @click="exportSession('html')" />
          </v-list>
        </v-menu>
        <v-btn size="small" variant="tonal" prepend-icon="mdi-refresh" :loading="detailLoading" @click="reloadActive">
          刷新
        </v-btn>
        <v-btn
          size="small"
          variant="text"
          color="error"
          @click="currentBranch && askDeleteBranch(currentBranch)"
        >
          删除当前分支
        </v-btn>
      </div>
    </div>

    <div v-if="branches.length > 1" class="branch-tabs-bar">
      <div class="branch-tabs-label">
        <v-icon size="15">mdi-source-branch</v-icon>
        <span>会话分支</span>
      </div>
      <div class="branch-tabs-main">
        <div class="branch-tabs-scroll">
          <div
            v-for="(branch, idx) in branches"
            :key="branch.id"
            role="button"
            tabindex="0"
            class="branch-tab"
            :class="{ 'is-viewing': branch.id === activeSessionId }"
            :title="branchTooltip(branch, idx)"
            @click="selectBranch(branch.id)"
            @keydown.enter="selectBranch(branch.id)"
            @keydown.space.prevent="selectBranch(branch.id)"
          >
            <v-icon size="13" class="branch-tab-icon">mdi-source-branch</v-icon>
            <span class="branch-tab-name">{{ branchLabel(branch, idx) }}</span>
            <span class="branch-tab-count">{{ branch.message_count }}</span>
            <span v-if="branch.is_active" class="branch-tab-active" title="当前生效分支" />
            <button
              type="button"
              class="branch-tab-delete"
              title="删除该分支"
              @click.stop="askDeleteBranch(branch)"
            >
              <v-icon size="13">mdi-close</v-icon>
            </button>
          </div>
        </div>
        <v-btn
          v-if="currentBranch && !currentBranch.is_active"
          size="x-small"
          variant="tonal"
          color="primary"
          class="branch-activate-btn"
          @click="activateCurrentBranch"
        >
          设为当前
        </v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-3">
      {{ error }}
    </v-alert>

    <v-skeleton-loader v-if="detailLoading && !detail" type="article" />

    <div v-else class="chat-layout">
      <div class="chat-card">
        <div ref="chatScrollEl" class="chat-scroll">
          <div v-if="detail?.compaction" class="chat-compaction-tip">
            <v-icon size="15">mdi-archive-outline</v-icon>
            <span>
              上下文已在 {{ formatDateTime(detail.compaction.created_at) }} 压缩（压缩前约
              {{ detail.compaction.tokens_before }} tokens）
            </span>
          </div>

          <div v-for="msg in visibleMessages" :key="msg.id" class="msg-row" :class="msg.role">
            <div v-if="msg.role === 'assistant'" class="chat-avatar chat-avatar--assistant">
              <v-icon size="18" color="white">mdi-robot-happy-outline</v-icon>
            </div>
            <div class="msg-main">
              <div
                class="msg-bubble"
                :class="{
                  'is-clickable': msg.role === 'assistant' && !msg.streaming,
                  'is-streaming': msg.streaming,
                  'is-selected':
                    !msg.streaming &&
                    msg.role === 'assistant' &&
                    msg.trace_id &&
                    selectedTraceId === msg.trace_id,
                }"
                @click="selectTrace(msg)"
              >
                <div v-if="msg.meta?.images?.length" class="msg-images">
                  <img
                    v-for="(img, idx) in msg.meta.images"
                    :key="idx"
                    :src="imageSrc(img)"
                    :alt="`图片 ${idx + 1}`"
                    class="msg-image"
                    loading="lazy"
                  />
                </div>
                <div v-if="msg.meta?.cards?.length" class="msg-cards">
                  <div
                    v-for="(rawCard, idx) in msg.meta.cards"
                    :key="idx"
                    class="msg-card-preview"
                  >
                    <template v-for="card in [cardData(rawCard)]" :key="idx">
                      <img
                        v-if="card.card_image?.url"
                        :src="card.card_image.url"
                        class="msg-card-image"
                        alt="卡片图片"
                        loading="lazy"
                      />
                      <div class="msg-card-body">
                        <div class="msg-card-title">
                          {{ card.main_title?.title || '模板卡片' }}
                        </div>
                        <div v-if="card.main_title?.desc" class="msg-card-desc">
                          {{ card.main_title.desc }}
                        </div>
                        <div v-if="card.sub_title_text" class="msg-card-subtitle">
                          {{ card.sub_title_text }}
                        </div>
                        <a
                          v-if="card.card_action?.url"
                          class="msg-card-link"
                          :href="card.card_action.url"
                          target="_blank"
                          rel="noopener"
                        >
                          查看详情
                          <v-icon size="12">mdi-open-in-new</v-icon>
                        </a>
                        <div v-if="card.button_list?.length" class="msg-card-buttons">
                          <span
                            v-for="(btn, bIdx) in card.button_list"
                            :key="bIdx"
                            class="msg-card-button"
                          >
                            {{ btn.text }}
                          </span>
                        </div>
                      </div>
                    </template>
                  </div>
                </div>
                <div v-if="msg.meta?.files?.length" class="msg-files">
                  <a
                    v-for="(file, idx) in msg.meta.files"
                    :key="idx"
                    class="msg-file-chip"
                    :href="file.url || '#'"
                    target="_blank"
                    rel="noopener"
                    :title="file.name || '文件'"
                  >
                    <v-icon size="15">mdi-paperclip</v-icon>
                    <span>{{ file.name || '文件' }}</span>
                  </a>
                </div>
                <div
                  v-if="msg.content && !isAttachmentPlaceholder(msg)"
                  class="msg-content markdown-body"
                  v-html="renderMarkdown(msg.content)"
                />
                <div v-if="msg.streaming" class="msg-progress">
                  <span class="msg-progress-dot" />
                  {{ msg.progress || (msg.content ? '生成中…' : '正在思考…') }}
                </div>
                <div class="msg-meta">
                  <span
                    v-if="isGroupSession && msg.role === 'user' && msg.meta?.sender_label"
                    class="msg-sender"
                    :title="msg.meta?.sender_umo || ''"
                  >
                    <v-icon size="12">mdi-account-outline</v-icon>
                    {{ msg.meta.sender_label }}
                  </span>
                  <span>{{ formatDateTime(msg.created_at) }}</span>
                  <span v-if="msg.streaming">流式输出中</span>
                </div>
                <button
                  v-if="msg.role === 'assistant' && msg.trace_id && !msg.streaming"
                  type="button"
                  class="msg-bubble-action"
                  title="查看该条回复的内部执行链"
                  @click.stop="selectTrace(msg)"
                >
                  <v-icon size="14">mdi-chart-timeline-variant</v-icon>
                </button>
              </div>
            </div>
            <div v-if="msg.role === 'user'" class="chat-avatar chat-avatar--user">
              <v-icon size="18">mdi-account</v-icon>
            </div>
          </div>

          <div v-if="!visibleMessages.length" class="chat-empty">
            <v-icon size="36" color="medium-emphasis">mdi-chat-outline</v-icon>
            <div class="text-body-2 muted mt-2">这个会话还没有可展示的消息</div>
          </div>
        </div>
        <div class="chat-footer-hint">
          <v-icon size="14" class="mr-1">mdi-information-outline</v-icon>
          只读会话记录 · 点击机器人的回复气泡，在右侧查看本轮内部执行链（思考 / 工具调用 / 耗时）
        </div>
      </div>

      <aside class="trace-panel">
        <template v-if="!selectedTraceId">
          <div class="trace-empty">
            <div class="trace-empty-icon">
              <v-icon size="24" color="primary">mdi-chart-timeline-variant</v-icon>
            </div>
            <div class="text-body-2 font-weight-medium mt-3">内部执行链</div>
            <div class="text-caption muted mt-1" style="text-align: center">
              点击左侧机器人的回复气泡<br />查看该条回复的思考、工具调用链与耗时
            </div>
          </div>
        </template>
        <template v-else>
          <div class="trace-panel-head">
            <div>
              <div class="trace-panel-title">内部执行链</div>
              <div class="trace-panel-sub mono">trace {{ selectedTraceId.slice(0, 16) }}…</div>
            </div>
            <v-btn icon variant="text" size="small" title="关闭" @click="clearSelection">
              <v-icon size="18">mdi-close</v-icon>
            </v-btn>
          </div>

          <div class="trace-panel-body">
            <v-skeleton-loader v-if="traceLoading" type="article" />
            <v-alert v-else-if="traceError" type="error" variant="tonal" density="compact">
              {{ traceError }}
            </v-alert>
            <template v-else>
              <div class="trace-metrics">
                <div class="trace-metric">
                  <span class="trace-metric-label">模型</span>
                  <span class="trace-metric-value mono">{{ traceMeta.model || '-' }}</span>
                </div>
                <div class="trace-metric">
                  <span class="trace-metric-label">首字耗时</span>
                  <span class="trace-metric-value">{{ formatMs(traceMeta.ttft_ms) }}</span>
                </div>
                <div class="trace-metric">
                  <span class="trace-metric-label">总耗时</span>
                  <span class="trace-metric-value">{{ formatMs(traceMeta.duration_ms) }}</span>
                </div>
                <div class="trace-metric">
                  <span class="trace-metric-label">Tokens</span>
                  <span class="trace-metric-value mono">
                    {{ traceMeta.prompt_tokens ?? 0 }} / {{ traceMeta.completion_tokens ?? 0 }}
                  </span>
                </div>
              </div>

              <section class="trace-section">
                <div class="trace-section-title">
                  <v-icon size="16">mdi-head-lightbulb-outline</v-icon>
                  Agent 思考
                </div>
                <pre v-if="selectedReasoning" class="trace-reasoning">{{ selectedReasoning }}</pre>
                <div v-else class="trace-muted-box">
                  本轮没有记录到思考内容（模型未输出 reasoning，或该消息不是模型消息）
                </div>
              </section>

              <section v-if="selectedToolCalls.length" class="trace-section">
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
                  <div v-if="call.result" class="tool-block">
                    <div class="tool-block-label">返回结果</div>
                    <JsonBlock :value="call.result" :max-height="260" />
                  </div>
                </div>
              </section>

              <section class="trace-section">
                <div class="trace-section-title">
                  <v-icon size="16">mdi-chart-timeline-variant</v-icon>
                  执行时间线
                </div>
                <div class="timeline">
                  <div
                    v-for="ev in traceEvents"
                    :key="ev.id"
                    class="timeline-item"
                    :class="{ 'is-clickable': hasEventDetails(ev) }"
                    @click="toggleEvent(ev)"
                  >
                    <div class="timeline-dot" :class="eventColor(ev)" />
                    <div class="timeline-content">
                      <div class="d-flex justify-space-between align-center gap-2">
                        <div class="d-flex align-center ga-2" style="min-width: 0">
                          <v-icon size="14" color="medium-emphasis">{{ eventIcon(ev) }}</v-icon>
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
                        :max-height="220"
                        class="timeline-json"
                      />
                    </div>
                  </div>
                  <div v-if="!traceEvents.length" class="trace-muted-box">暂无 Trace 事件</div>
                </div>
              </section>
            </template>
          </div>
        </template>
      </aside>
    </div>

  </div>

    <v-dialog v-model="deleteDialog" max-width="480">
      <v-card class="pa-6">
        <div class="text-h6 font-weight-semibold mb-2">{{ deleteDialogTitle }}</div>
        <div class="page-subtitle" style="margin-top: 0">{{ deleteDialogText }}</div>
        <div v-if="deleteDialogIds.length > 1" class="delete-branch-list">
          <div v-for="id in deleteDialogIds" :key="id" class="mono">{{ id }}</div>
        </div>
        <div class="d-flex justify-end ga-2 mt-5">
          <v-btn variant="text" :disabled="deletingBranches" @click="deleteDialog = false">取消</v-btn>
          <v-btn color="error" :loading="deletingBranches" @click="confirmDelete">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="aliasDialog" max-width="520">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-3">
          <div>
            <div class="text-h6 font-weight-semibold">设置会话别名</div>
            <div class="field-hint">别名用于会话列表、聊天标题与日志显示，不会影响 UMO 路由</div>
          </div>
          <v-btn icon variant="text" size="small" @click="aliasDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="aliasError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ aliasError }}
        </v-alert>
        <div class="alias-umo-box mono">{{ aliasTargetUmo }}</div>
        <v-text-field
          v-model="aliasValue"
          label="别名"
          placeholder="输入会话别名"
          autofocus
          class="mt-3"
          @keyup.enter="saveAlias"
        />
        <div class="d-flex align-center ga-2 mt-2">
          <v-btn
            v-if="aliasOriginal"
            variant="text"
            color="error"
            :disabled="aliasSaving"
            @click="clearAlias"
          >
            清除别名
          </v-btn>
          <v-spacer />
          <v-btn variant="text" @click="aliasDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="aliasSaving" @click="saveAlias">保存别名</v-btn>
        </div>
      </v-card>
    </v-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { apiDelete, apiGet, apiPost, apiPut } from '@/api/client'
import JsonBlock from '@/components/common/JsonBlock.vue'
import { useUiStore } from '@/stores/ui'
import { renderMarkdown } from '@/utils/markdown'
import { formatDateTime } from '@/utils/time'

interface SessionRow {
  id: string
  umo: string
  platform: string
  adapter_id: string
  title: string
  alias?: string
  display_name?: string
  created_at: number
  updated_at: number
}

interface MessageRow {
  id: number | string
  session_id: string
  trace_id: string
  role: string
  content: string
  content_type: string
  meta: Record<string, any>
  created_at: number
  streaming?: boolean
  progress?: string
}

interface StreamingMessage {
  trace_id: string
  content: string
  progress: string
  started_at: number
  finished: boolean
  error: string
}

interface TraceEvent {
  id: number
  trace_id: string
  ts: number
  event: string
  data: Record<string, any>
}

interface SessionDetail {
  session: SessionRow
  messages: MessageRow[]
  compaction: any
}

interface BranchRow {
  id: string
  title: string
  umo: string
  created_at: number
  updated_at: number
  message_count: number
  is_active: boolean
  is_viewing: boolean
}

interface ToolCallInfo {
  id: string
  name: string
  arguments: string
  hasResult: boolean
  isError: boolean
  result: string
}

const route = useRoute()
const ui = useUiStore()

const sessions = ref<SessionRow[]>([])
const loading = ref(false)
const error = ref('')
const sessionSearch = ref('')

const aliasDialog = ref(false)
const aliasTargetUmo = ref('')
const aliasValue = ref('')
const aliasOriginal = ref('')
const aliasSaving = ref(false)
const aliasError = ref('')

const activeSessionId = ref('')
const branches = ref<BranchRow[]>([])
const deleteDialog = ref(false)
const deleteDialogTitle = ref('')
const deleteDialogText = ref('')
const deleteDialogIds = ref<string[]>([])
const deletingBranches = ref(false)
const deleteMode = ref<'branch' | 'group'>('branch')
const deleteInitiatorId = ref('')
const currentBranch = computed(
  () => branches.value.find((branch) => branch.id === activeSessionId.value) || null,
)
const detail = ref<SessionDetail | null>(null)
const detailLoading = ref(false)
const chatScrollEl = ref<HTMLElement | null>(null)

const streamingMessages = ref<Record<string, StreamingMessage>>({})

const selectedTraceId = ref('')
const selectedMessageId = ref<number | string | null>(null)
const traceEvents = ref<TraceEvent[]>([])
const traceLoading = ref(false)
const traceError = ref('')
const expandedEventId = ref<number | null>(null)

let eventSource: EventSource | null = null
let detailRefreshTimer: number | undefined
let traceRefreshTimer: number | undefined
let sessionsRefreshTimer: number | undefined

const sessionGroups = computed(() => {
  const byUmo = new Map<
    string,
    { session: SessionRow; count: number; titles: string[]; ids: string[] }
  >()
  for (const session of sessions.value) {
    const key = session.umo || session.id
    const existing = byUmo.get(key)
    if (!existing) {
      byUmo.set(key, {
        session,
        count: 1,
        titles: [session.title || ''],
        ids: [session.id],
      })
    } else {
      existing.count += 1
      existing.titles.push(session.title || '')
      existing.ids.push(session.id)
      // Prefer the active/newest branch as representative.
      if (session.updated_at > existing.session.updated_at) {
        existing.session = session
      }
    }
  }
  return Array.from(byUmo.values())
})

const filteredSessions = computed(() => {
  const q = sessionSearch.value.trim().toLowerCase()
  if (!q) return sessionGroups.value
  return sessionGroups.value.filter((group) => {
    const s = group.session
    const text = `${s.id} ${s.umo} ${s.platform} ${s.adapter_id} ${s.title} ${
      s.alias || ''
    } ${group.titles.join(' ')} ${group.ids.join(' ')}`.toLowerCase()
    return text.includes(q)
  })
})

const isGroupSession = computed(() =>
  String(detail.value?.session?.umo || '').includes(':group:')
)

const visualMessages = computed<MessageRow[]>(() => {
  const persisted = detail.value?.messages || []
  const persistedFinalTraces = new Set(
    persisted
      .filter(
        (m) =>
          m.role === 'assistant' &&
          m.trace_id &&
          (m.content || '').trim().length > 0 &&
          !m.meta?.tool_calls?.length,
      )
      .map((m) => m.trace_id),
  )
  const extra: MessageRow[] = Object.values(streamingMessages.value)
    .filter((s) => !persistedFinalTraces.has(s.trace_id))
    .sort((a, b) => a.started_at - b.started_at)
    .map((s) => ({
      id: `stream-${s.trace_id}`,
      session_id: activeSessionId.value,
      trace_id: s.trace_id,
      role: 'assistant',
      content: s.content,
      content_type: 'text',
      meta: {},
      created_at: s.started_at,
      streaming: true,
      progress: s.finished ? (s.error ? '' : '生成结束，正在同步…') : s.progress,
    }))
  return [...persisted, ...extra]
})

const visibleMessages = computed(() =>
  visualMessages.value.filter(
    (m) =>
      m.streaming ||
      m.role === 'user' ||
      (m.role === 'assistant' && (m.content || '').trim().length > 0),
  ),
)

const selectedMessages = computed(() =>
  selectedTraceId.value
    ? visualMessages.value.filter((m) => m.trace_id === selectedTraceId.value)
    : [],
)

const selectedReasoning = computed(() =>
  selectedMessages.value
    .filter((m) => m.role === 'assistant')
    .map((m) => m.meta?.reasoning_content)
    .filter((v): v is string => typeof v === 'string' && v.trim().length > 0)
    .join('\n\n'),
)

const traceMeta = computed(() => {
  const start = traceEvents.value.find((e) => e.event === 'agent_start')?.data || {}
  const end = traceEvents.value.find((e) => e.event === 'agent_end')?.data || {}
  const first = traceEvents.value.find((e) => e.event === 'first_token')?.data || {}
  const usage = (end.usage || {}) as Record<string, any>
  return {
    model: start.model || '',
    ttft_ms: first.ttft_ms ?? end.ttft_ms ?? 0,
    duration_ms: end.duration_ms ?? 0,
    prompt_tokens: usage.prompt_tokens ?? 0,
    completion_tokens: usage.completion_tokens ?? 0,
  }
})

const selectedToolCalls = computed<ToolCallInfo[]>(() => {
  const calls: ToolCallInfo[] = []
  const byId: Record<string, ToolCallInfo> = {}
  for (const ev of traceEvents.value) {
    if (ev.event === 'agent_tool_call') {
      const id = String(ev.data.id || `call_${calls.length}`)
      const call: ToolCallInfo = {
        id,
        name: String(ev.data.tool || 'unknown'),
        arguments: String(ev.data.arguments ?? ''),
        hasResult: false,
        isError: false,
        result: '',
      }
      calls.push(call)
      byId[id] = call
    } else if (ev.event === 'agent_tool_result') {
      const id = String(ev.data.id || '')
      const call = byId[id]
      if (call) {
        call.hasResult = true
        call.isError = Boolean(ev.data.is_error)
      }
    }
  }
  // Fallback: reconstruct from assistant tool_calls metadata if trace events are absent.
  if (!calls.length) {
    for (const msg of selectedMessages.value) {
      if (msg.role !== 'assistant' || !Array.isArray(msg.meta?.tool_calls)) continue
      for (const tc of msg.meta.tool_calls) {
        const fn = tc.function || {}
        const call: ToolCallInfo = {
          id: String(tc.id || `call_${calls.length}`),
          name: String(fn.name || 'unknown'),
          arguments: String(fn.arguments || ''),
          hasResult: false,
          isError: false,
          result: '',
        }
        calls.push(call)
        byId[call.id] = call
      }
    }
  }
  // Attach full tool results stored in tool messages.
  for (const msg of selectedMessages.value) {
    if (msg.role !== 'tool') continue
    const callId = String(msg.meta?.tool_call_id || '')
    const call = byId[callId]
    if (call) {
      call.hasResult = true
      call.isError = call.isError || Boolean(msg.meta?.is_error)
      call.result = msg.content || ''
    }
  }
  return calls
})

function cardData(raw: any): Record<string, any> {
  if (!raw) return {}
  return raw.card && typeof raw.card === 'object' ? raw.card : raw
}

function isAttachmentPlaceholder(msg: MessageRow): boolean {
  if (msg.role !== 'user') return false
  const text = (msg.content || '').trim()
  if (text !== '[图片]' && text !== '[文件]') return false
  return Boolean(msg.meta?.images?.length || msg.meta?.files?.length)
}

function imageSrc(image: any): string {
  if (!image) return ''
  if (image.url) return String(image.url)
  if (image.base64) {
    const raw = String(image.base64)
    if (raw.startsWith('data:')) return raw
    return `data:${image.mime_type || 'image/png'};base64,${raw}`
  }
  return ''
}

function formatMs(value?: number | null) {
  if (!value) return '0 ms'
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`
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
    agent_end: '模型完成',
    response_sent: '发送回复',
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
    stream_stats: '流式统计',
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
  if (ev.event === 'agent_end') return 'mdi-flag-checkered'
  if (ev.event === 'response_sent') return 'mdi-send-outline'
  if (ev.event === 'pipeline_end') return 'mdi-check-network-outline'
  if (ev.event === 'prompt_template_expanded') return 'mdi-text-box-check-outline'
  if (ev.event === 'tool_blocked') return 'mdi-shield-alert-outline'
  if (ev.event.startsWith('overflow_recovery')) return 'mdi-lifebuoy'
  if (ev.event.includes('error')) return 'mdi-alert-circle-outline'
  return 'mdi-circle-small'
}

function eventColor(ev: TraceEvent) {
  if (ev.event === 'tool_blocked' || ev.event.includes('error')) return 'is-error'
  if (ev.event.startsWith('overflow_recovery')) return 'is-warning'
  if (ev.event === 'prompt_template_expanded') return 'is-primary'
  if (ev.event === 'agent_tool_call' || ev.event === 'agent_step') return 'is-primary'
  if (ev.event === 'agent_tool_result' || ev.event === 'agent_end') return 'is-success'
  if (ev.event === 'first_token') return 'is-warning'
  return ''
}

function eventSummary(ev: TraceEvent) {
  const d = ev.data || {}
  switch (ev.event) {
    case 'agent_start':
      return `模型 ${d.model || '-'}`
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
    case 'agent_end':
      return `总耗时 ${d.duration_ms ?? 0} ms · 回复 ${d.reply_chars ?? 0} 字符`
    case 'response_sent':
      return `${d.streaming ? '流式' : '非流式'} · ${d.chars ?? 0} 字符${
        d.send_duration_ms ? ` · 发送 ${d.send_duration_ms} ms` : ''
      }`
    case 'pipeline_end':
      return `状态 ${d.status || '-'}${d.duration_ms ? ` · ${d.duration_ms} ms` : ''}`
    case 'compaction_start':
      return `${d.messages ?? 0} 条消息 · ${d.tokens_before ?? 0} tokens`
    case 'compaction_end':
      return `摘要 ${d.summary_chars ?? 0} 字符`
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

function eventBaseTs() {
  return traceEvents.value.length ? traceEvents.value[0].ts : 0
}

function relativeMs(ev: TraceEvent) {
  return Math.max(0, Math.round((ev.ts - eventBaseTs()) * 1000))
}

function hasEventDetails(ev: TraceEvent) {
  return Boolean(ev.data && Object.keys(ev.data).length)
}

function toggleEvent(ev: TraceEvent) {
  if (!hasEventDetails(ev)) return
  expandedEventId.value = expandedEventId.value === ev.id ? null : ev.id
}

async function loadSessions() {
  loading.value = true
  error.value = ''
  try {
    sessions.value = await apiGet<SessionRow[]>('/sessions')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function openSession(id: string) {
  activeSessionId.value = id
  branches.value = []
  streamingMessages.value = {}
  selectedTraceId.value = ''
  selectedMessageId.value = null
  traceEvents.value = []
  traceError.value = ''
  expandedEventId.value = null
  await loadDetail()
}

function branchTooltip(branch: BranchRow, idx: number) {
  return `${branchLabel(branch, idx)} · ${branch.id} · ${branch.message_count} 条消息${
    branch.is_active ? ' · 当前生效分支' : ''
  }`
}

function branchLabel(branch: BranchRow, idx: number) {
  const umo = detail.value?.session?.umo || branch.umo
  const title = String(branch.title || '')
  if (!title || title === umo) return idx === 0 ? '主会话' : `分支 ${idx + 1}`
  const parts = title.split(' · ')
  const suffix = parts.length > 1 ? parts.slice(1).join(' · ') : title
  return suffix || `分支 ${idx + 1}`
}

async function loadBranches() {
  if (!activeSessionId.value) return
  try {
    const rows = await apiGet<BranchRow[]>(`/sessions/${activeSessionId.value}/branches`)
    if (rows.length) branches.value = rows
  } catch {
    branches.value = []
  }
}

async function selectBranch(id: string) {
  if (id === activeSessionId.value) return
  activeSessionId.value = id
  selectedTraceId.value = ''
  selectedMessageId.value = null
  traceEvents.value = []
  traceError.value = ''
  expandedEventId.value = null
  streamingMessages.value = {}
  await loadDetail()
}

async function activateCurrentBranch() {
  if (!activeSessionId.value) return
  try {
    await apiPost(`/sessions/${activeSessionId.value}/activate`, {})
    ui.notify('已设为当前会话分支')
    await loadBranches()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

let detailRequestSeq = 0

async function loadDetail() {
  if (!activeSessionId.value) return
  const seq = ++detailRequestSeq
  const targetId = activeSessionId.value
  detailLoading.value = true
  error.value = ''
  try {
    const [nextDetail, branchRows] = await Promise.all([
      apiGet<SessionDetail>(`/sessions/${targetId}/messages`),
      apiGet<BranchRow[]>(`/sessions/${targetId}/branches`).catch(() => null),
    ])
    if (seq !== detailRequestSeq || targetId !== activeSessionId.value) return
    detail.value = nextDetail
    if (Array.isArray(branchRows) && branchRows.length) {
      branches.value = branchRows
    }
    pruneStreamingFromDetail()
    await nextTick()
    scrollToBottom()
  } catch (err) {
    if (seq === detailRequestSeq) {
      error.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    if (seq === detailRequestSeq) detailLoading.value = false
  }
}

async function reloadActive() {
  await loadDetail()
  if (selectedTraceId.value) {
    await loadTrace(selectedTraceId.value)
  }
}

function exportSession(format: 'jsonl' | 'html') {
  if (!activeSessionId.value) return
  const link = document.createElement('a')
  link.href = `/api/v1/sessions/${activeSessionId.value}/export?format=${format}`
  link.download = `session_${activeSessionId.value}.${format}`
  document.body.appendChild(link)
  link.click()
  link.remove()
}

function backToList() {
  activeSessionId.value = ''
  branches.value = []
  detail.value = null
  streamingMessages.value = {}
  selectedTraceId.value = ''
  traceEvents.value = []
  loadSessions()
}

function scrollToBottom() {
  const el = chatScrollEl.value
  if (el) el.scrollTop = el.scrollHeight
}

async function selectTrace(msg: MessageRow) {
  if (msg.role !== 'assistant' || !msg.trace_id || msg.streaming) return
  selectedMessageId.value = msg.id
  selectedTraceId.value = msg.trace_id
  await loadTrace(msg.trace_id)
}

async function loadTrace(traceId: string, silent = false) {
  if (!silent) {
    traceLoading.value = true
    expandedEventId.value = null
  }
  traceError.value = ''
  try {
    traceEvents.value = await apiGet<TraceEvent[]>(`/traces/${traceId}`)
  } catch (err) {
    if (!silent) {
      traceEvents.value = []
      traceError.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    if (!silent) traceLoading.value = false
  }
}

function scheduleSessionsRefresh() {
  if (sessionsRefreshTimer) window.clearTimeout(sessionsRefreshTimer)
  sessionsRefreshTimer = window.setTimeout(() => {
    if (!activeSessionId.value) void loadSessions()
  }, 300)
}

function scheduleDetailRefresh() {
  if (detailRefreshTimer) window.clearTimeout(detailRefreshTimer)
  detailRefreshTimer = window.setTimeout(async () => {
    if (!activeSessionId.value) return
    try {
      detail.value = await apiGet<SessionDetail>(`/sessions/${activeSessionId.value}/messages`)
      pruneStreamingFromDetail()
      await nextTick()
      scrollToBottom()
    } catch {
      // ignore background refresh errors; manual refresh still available
    }
  }, 250)
}

function scheduleTraceRefresh() {
  if (traceRefreshTimer) window.clearTimeout(traceRefreshTimer)
  traceRefreshTimer = window.setTimeout(() => {
    if (selectedTraceId.value) void loadTrace(selectedTraceId.value, true)
  }, 200)
}

function pruneStreamingFromDetail() {
  const persistedFinalTraces = new Set(
    (detail.value?.messages || [])
      .filter(
        (m) =>
          m.role === 'assistant' &&
          m.trace_id &&
          (m.content || '').trim().length > 0 &&
          !m.meta?.tool_calls?.length,
      )
      .map((m) => m.trace_id),
  )
  let changed = false
  for (const traceId of Object.keys(streamingMessages.value)) {
    if (persistedFinalTraces.has(traceId)) {
      delete streamingMessages.value[traceId]
      changed = true
    }
  }
  if (changed) streamingMessages.value = { ...streamingMessages.value }
}

function handleSessionStream(data: Record<string, any>) {
  if (!activeSessionId.value || data.session_id !== activeSessionId.value) return
  const traceId = String(data.trace_id || '')
  const type = String(data.type || '')
  if (!traceId) return
  const now = Number(data.ts || Date.now() / 1000)
  let entry = streamingMessages.value[traceId]
  if (!entry) {
    if (type === 'finished') return
    streamingMessages.value[traceId] = {
      trace_id: traceId,
      content: '',
      progress: '',
      started_at: now,
      finished: false,
      error: '',
    }
    entry = streamingMessages.value[traceId]
  }
  if (type === 'text_delta') {
    entry.content += String(data.text || '')
    entry.progress = ''
  } else if (type === 'progress') {
    entry.progress = String(data.text || '')
  } else if (type === 'error') {
    const text = String(data.text || '')
    entry.content = entry.content ? `${entry.content}\n\n${text}` : text
    entry.progress = ''
    entry.error = text
  } else if (type === 'finished') {
    entry.finished = true
    entry.progress = ''
    scheduleDetailRefresh()
    window.setTimeout(() => {
      const current = streamingMessages.value[traceId]
      if (current?.finished && !current.error) {
        delete streamingMessages.value[traceId]
        streamingMessages.value = { ...streamingMessages.value }
      }
    }, 2500)
  }
  void nextTick(() => scrollToBottom())
}

function connectSse() {
  eventSource = new EventSource('/api/v1/stream/events')
  eventSource.onmessage = (msg) => {
    try {
      const payload = JSON.parse(msg.data)
      if (payload.topic === 'session_message') {
        const data = payload.data || {}
        if (activeSessionId.value) {
          if (data.session_id === activeSessionId.value) scheduleDetailRefresh()
        } else {
          scheduleSessionsRefresh()
        }
      } else if (payload.topic === 'session_stream') {
        handleSessionStream(payload.data || {})
      } else if (payload.topic === 'trace') {
        const data = payload.data || {}
        if (selectedTraceId.value && data.trace_id === selectedTraceId.value) {
          scheduleTraceRefresh()
        }
      }
    } catch {
      // ignore heartbeat / malformed frames
    }
  }
}

function clearSelection() {
  selectedTraceId.value = ''
  selectedMessageId.value = null
  traceEvents.value = []
  traceError.value = ''
}

function openAliasDialog(umo: string, currentAlias: string) {
  aliasTargetUmo.value = umo
  aliasValue.value = currentAlias || ''
  aliasOriginal.value = currentAlias || ''
  aliasError.value = ''
  aliasDialog.value = true
}

async function applyAlias(value: string) {
  aliasSaving.value = true
  aliasError.value = ''
  try {
    await apiPut('/aliases', { umo: aliasTargetUmo.value, alias: value })
    aliasDialog.value = false
    ui.notify(value ? '别名已保存' : '别名已清除')
    if (activeSessionId.value) {
      await reloadActive()
    } else {
      await loadSessions()
    }
  } catch (err) {
    aliasError.value = err instanceof Error ? err.message : String(err)
  } finally {
    aliasSaving.value = false
  }
}

async function saveAlias() {
  await applyAlias(aliasValue.value.trim())
}

async function clearAlias() {
  await applyAlias('')
}

function askDeleteBranch(branch: BranchRow) {
  deleteMode.value = 'branch'
  deleteDialogTitle.value = '删除会话分支'
  deleteDialogText.value = `将删除分支「${branch.title || branch.id}」（${branch.message_count} 条消息），删除后不可恢复。${
    branch.id === activeSessionId.value ? '当前正在查看该分支，删除后会自动切换到其他分支。' : ''
  }`
  deleteDialogIds.value = [branch.id]
  deleteInitiatorId.value = branch.id
  deleteDialog.value = true
}

function askDeleteGroup(group: { session: SessionRow; count: number; ids: string[] }) {
  if (group.count <= 1) {
    deleteMode.value = 'branch'
    deleteDialogTitle.value = '删除会话'
    deleteDialogText.value = `将删除会话 ${group.session.id} 及其全部消息，删除后不可恢复。`
    deleteDialogIds.value = [group.session.id]
    deleteInitiatorId.value = ''
    deleteDialog.value = true
    return
  }
  deleteMode.value = 'group'
  deleteDialogTitle.value = '删除整个会话组'
  deleteDialogText.value = `该会话包含 ${group.count} 个分支，将全部删除（共 ${group.count} 条分支记录），删除后不可恢复。`
  deleteDialogIds.value = [...group.ids]
  deleteInitiatorId.value = ''
  deleteDialog.value = true
}

async function confirmDelete() {
  deletingBranches.value = true
  try {
    for (const id of deleteDialogIds.value) {
      await apiDelete(`/sessions/${id}`)
    }
    deleteDialog.value = false
    ui.notify('已删除')
    if (deleteMode.value === 'group') {
      if (!activeSessionId.value) {
        await loadSessions()
      } else {
        backToList()
      }
      return
    }
    const deletedId = deleteDialogIds.value[0]
    if (activeSessionId.value === deletedId) {
      const remaining = branches.value.filter((b) => b.id !== deletedId)
      if (remaining.length) {
        const next = remaining.find((b) => b.is_active) || remaining[0]
        activeSessionId.value = next.id
        await loadDetail()
      } else {
        backToList()
      }
    } else {
      branches.value = branches.value.filter((b) => b.id !== deletedId)
      await loadBranches()
    }
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deletingBranches.value = false
  }
}

onMounted(async () => {
  await loadSessions()
  connectSse()
  if (route.query.session) {
    await openSession(String(route.query.session))
  }
})

onUnmounted(() => {
  eventSource?.close()
  if (detailRefreshTimer) window.clearTimeout(detailRefreshTimer)
  if (traceRefreshTimer) window.clearTimeout(traceRefreshTimer)
  if (sessionsRefreshTimer) window.clearTimeout(sessionsRefreshTimer)
})
</script>

<style scoped>
/* ---------------- Session list ---------------- */
.page-header {
  align-items: flex-end;
}
.session-alias-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.session-alias-line {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}
.session-alias {
  font-size: 0.88rem;
  font-weight: 600;
  color: rgb(var(--v-theme-on-surface));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 360px;
}
.session-alias.is-empty {
  color: var(--alice-subtle);
  font-weight: 400;
}
.session-umo {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 460px;
}
.alias-umo-box {
  padding: 9px 12px;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: var(--alice-muted);
  font-size: 12px;
  word-break: break-all;
}

/* ---------------- Chat workspace ---------------- */
.chat-workspace {
  display: flex;
  flex-direction: column;
  min-height: calc(100vh - var(--alice-toolbar-height) - 64px);
}
.chat-header-card {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  padding: 14px 18px;
  margin-bottom: 14px;
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  flex-wrap: wrap;
}
.chat-session-title {
  font-size: 1rem;
  font-weight: 600;
  line-height: 1.35;
  color: rgb(var(--v-theme-on-surface));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 560px;
}
.chat-session-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 3px;
  color: var(--alice-subtle);
  font-size: 11.5px;
  min-width: 0;
}
.chat-umo {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 420px;
}
.chat-avatar {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  flex-shrink: 0;
}
.chat-avatar--assistant {
  background: linear-gradient(135deg, rgb(var(--v-theme-primary)), rgb(var(--v-theme-secondary)));
  color: #fff;
}
.chat-avatar--user {
  background: rgba(var(--v-theme-primary), 0.12);
  color: rgb(var(--v-theme-primary));
}

.chat-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 390px;
  gap: 16px;
  align-items: start;
  flex: 1;
  min-height: 0;
}
.chat-card {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  overflow: hidden;
  height: calc(100vh - var(--alice-toolbar-height) - 170px);
  min-height: 460px;
}
.chat-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 20px 22px 12px;
  background: rgb(var(--v-theme-containerBg));
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.chat-compaction-tip {
  align-self: center;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(var(--v-theme-primary), 0.07);
  color: var(--alice-muted);
  font-size: 11.5px;
}
.msg-row {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  max-width: 100%;
}
.msg-row.user {
  flex-direction: row;
  justify-content: flex-end;
}
.msg-row.assistant {
  justify-content: flex-start;
}
.msg-main {
  max-width: 78%;
  min-width: 0;
}
.msg-bubble {
  padding: 10px 14px;
  border-radius: 16px;
  border: 1px solid transparent;
  cursor: default;
  transition: border-color 0.18s ease, box-shadow 0.18s ease;
}
.msg-bubble.is-clickable {
  cursor: pointer;
}
.msg-row.user .msg-bubble {
  background: rgba(var(--v-theme-primary), 0.12);
  border-top-right-radius: 5px;
  color: rgb(var(--v-theme-on-surface));
}
.msg-row.assistant .msg-bubble {
  background: rgb(var(--v-theme-surface));
  border-color: var(--alice-border);
  border-top-left-radius: 5px;
}
.msg-bubble.is-clickable:hover {
  border-color: rgba(var(--v-theme-primary), 0.45);
}
.msg-bubble.is-selected {
  border-color: rgb(var(--v-theme-primary)) !important;
  box-shadow: 0 0 0 2px rgba(var(--v-theme-primary), 0.16);
}
.msg-content {
  font-size: 0.875rem;
  line-height: 1.65;
  word-break: break-word;
}
.msg-images {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 8px;
}
.msg-image {
  display: block;
  max-width: 100%;
  max-height: 320px;
  width: auto;
  border-radius: 12px;
  border: 1px solid var(--alice-border);
  object-fit: contain;
  background: rgba(var(--v-theme-on-surface), 0.03);
}
.msg-content :deep(.markdown-body),
.msg-content.markdown-body {
  font-size: 0.875rem;
  line-height: 1.65;
}
.msg-content :deep(p:first-child),
.msg-content.markdown-body > :first-child {
  margin-top: 0;
}
.msg-content :deep(p:last-child),
.msg-content.markdown-body > :last-child {
  margin-bottom: 0;
}
.msg-content :deep(h1),
.msg-content :deep(h2),
.msg-content :deep(h3),
.msg-content :deep(h4) {
  margin: 0.5em 0 0.3em;
  padding-bottom: 0;
  border-bottom: 0;
  font-size: 1rem;
  line-height: 1.4;
}
.msg-content :deep(ul),
.msg-content :deep(ol) {
  margin: 0.35em 0;
}
.msg-content :deep(pre) {
  margin: 0.5em 0;
}
.msg-cards {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 8px;
}
.msg-card-preview {
  display: flex;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  background: rgba(var(--v-theme-primary), 0.04);
  max-width: 460px;
}
.msg-card-image {
  width: 112px;
  height: 74px;
  object-fit: cover;
  border-radius: 8px;
  flex-shrink: 0;
  background: rgba(var(--v-theme-on-surface), 0.05);
}
.msg-card-body {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.msg-card-title {
  font-weight: 600;
  font-size: 13px;
  line-height: 1.35;
}
.msg-card-desc,
.msg-card-subtitle {
  color: var(--alice-subtle);
  font-size: 11.5px;
  line-height: 1.45;
  word-break: break-word;
}
.msg-card-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 4px;
}
.msg-card-button {
  padding: 2px 8px;
  border-radius: 7px;
  border: 1px solid rgba(var(--v-theme-primary), 0.3);
  background: rgba(var(--v-theme-primary), 0.08);
  color: rgb(var(--v-theme-primary));
  font-size: 11px;
}
.msg-card-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: rgb(var(--v-theme-primary));
  font-size: 11.5px;
  text-decoration: none;
  margin-top: 2px;
}
.msg-files {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 6px;
}
.msg-file-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border: 1px solid var(--alice-border);
  border-radius: 8px;
  background: rgba(var(--v-theme-primary), 0.06);
  color: rgb(var(--v-theme-primary));
  font-size: 12px;
  text-decoration: none;
  max-width: 240px;
}
.msg-file-chip span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.msg-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
  color: var(--alice-subtle);
  font-size: 10.5px;
  flex-wrap: wrap;
}
.msg-progress {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
  color: var(--alice-subtle);
  font-size: 12px;
}
.msg-progress-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: rgb(var(--v-theme-primary));
  animation: msg-progress-pulse 1.1s ease-in-out infinite;
}
@keyframes msg-progress-pulse {
  0%,
  100% {
    opacity: 0.25;
    transform: scale(0.85);
  }
  50% {
    opacity: 1;
    transform: scale(1);
  }
}
.msg-row.user .msg-meta {
  justify-content: flex-end;
}
.msg-sender {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-weight: 600;
  color: rgb(var(--v-theme-primary));
}
.msg-bubble {
  position: relative;
}
.msg-bubble-action {
  position: absolute;
  top: 5px;
  right: 6px;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border: 0;
  border-radius: 7px;
  background: rgba(var(--v-theme-primary), 0.1);
  color: rgb(var(--v-theme-primary));
  cursor: pointer;
  opacity: 0;
  transform: translateY(-2px);
  transition: opacity 0.16s ease, transform 0.16s ease, background-color 0.16s ease;
}
.msg-row.assistant .msg-bubble:hover .msg-bubble-action,
.msg-row.assistant .msg-bubble.is-selected .msg-bubble-action,
.msg-bubble-action:focus-visible {
  opacity: 1;
  transform: translateY(0);
}
.msg-bubble-action:hover {
  background: rgba(var(--v-theme-primary), 0.2);
}
.chat-empty {
  margin: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 16px;
}
.chat-footer-hint {
  display: flex;
  align-items: center;
  padding: 9px 16px;
  border-top: 1px solid var(--alice-border);
  color: var(--alice-subtle);
  font-size: 11.5px;
  background: rgb(var(--v-theme-surface));
}

/* ---------------- Trace side panel ---------------- */
.trace-panel {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  height: calc(100vh - var(--alice-toolbar-height) - 170px);
  min-height: 460px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.trace-empty {
  margin: auto;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 32px;
}
.trace-empty-icon {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  border-radius: 16px;
  background: var(--alice-soft);
}
.trace-panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 16px 12px;
  border-bottom: 1px solid var(--alice-border);
}
.trace-panel-title {
  font-size: 0.95rem;
  font-weight: 600;
}
.trace-panel-sub {
  margin-top: 2px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.trace-panel-body {
  flex: 1;
  overflow-y: auto;
  padding: 14px 16px 20px;
}
.trace-metrics {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-bottom: 16px;
}
.trace-metric {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 9px 10px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.035);
  min-width: 0;
}
.trace-metric-label {
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.trace-metric-value {
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(var(--v-theme-on-surface));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.trace-section {
  margin-bottom: 18px;
}
.trace-section:last-child {
  margin-bottom: 0;
}
.trace-section-title {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(var(--v-theme-on-surface), 0.82);
}
.trace-reasoning {
  margin: 0;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(var(--v-theme-primary), 0.05);
  border: 1px solid rgba(var(--v-theme-primary), 0.14);
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 240px;
  overflow-y: auto;
  font-family: var(--alice-font-mono);
  color: rgba(var(--v-theme-on-surface), 0.82);
}
.trace-muted-box {
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.035);
  color: var(--alice-subtle);
  font-size: 12px;
  line-height: 1.55;
}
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
.tool-block + .tool-block {
  margin-top: 8px;
}
.tool-block-label {
  margin-bottom: 4px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.tool-block pre {
  margin: 0;
  padding: 8px 10px;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  font-size: 11.5px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 180px;
  overflow-y: auto;
  font-family: var(--alice-font-mono);
}
.timeline {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.timeline-item {
  display: flex;
  gap: 10px;
  padding: 6px 6px 8px;
  border-radius: 10px;
}
.timeline-item.is-clickable {
  cursor: pointer;
}
.timeline-item.is-clickable:hover {
  background: rgba(var(--v-theme-on-surface), 0.03);
}
.timeline-dot {
  width: 8px;
  height: 8px;
  margin-top: 6px;
  border-radius: 50%;
  background: rgba(var(--v-theme-on-surface), 0.24);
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
  font-size: 12px;
  color: rgba(var(--v-theme-on-surface), 0.86);
}
.timeline-summary {
  margin-top: 2px;
  color: var(--alice-muted);
  font-size: 11.5px;
  line-height: 1.5;
  word-break: break-word;
}
.timeline-json {
  margin: 8px 0 0;
}
@media (max-width: 1180px) {
  .chat-layout {
    grid-template-columns: 1fr;
  }
  .chat-card,
  .trace-panel {
    height: auto;
    min-height: 360px;
  }
  .chat-scroll {
    max-height: 52vh;
  }
  .trace-panel {
    max-height: 60vh;
  }
  .trace-panel-body {
    max-height: calc(60vh - 60px);
  }
}

/* ---------------- Session branch tabs ---------------- */
.branch-tabs-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 10px;
  margin-bottom: 10px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
  background: rgb(var(--v-theme-surface));
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
}
.branch-tabs-label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
  padding: 0 4px 0 2px;
  color: var(--alice-subtle);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
  white-space: nowrap;
}
.branch-tabs-main {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  flex: 1;
  min-width: 0;
}
.branch-tabs-scroll {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  flex: 1;
  min-width: 0;
  padding: 2px;
}
.branch-tab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  padding: 0 9px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  color: var(--alice-subtle);
  font-size: 11.5px;
  white-space: nowrap;
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.branch-tab:hover {
  background: rgba(var(--v-theme-primary), 0.06);
  color: rgba(var(--v-theme-on-surface), 0.86);
}
.branch-tab.is-viewing {
  border-color: rgba(var(--v-theme-primary), 0.32);
  background: rgba(var(--v-theme-primary), 0.1);
  color: rgb(var(--v-theme-primary));
  font-weight: 600;
}
.branch-tab-icon {
  opacity: 0.7;
  flex-shrink: 0;
}
.branch-tab.is-viewing .branch-tab-icon {
  opacity: 1;
}
.branch-tab-delete {
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  margin-left: 1px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--alice-subtle);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.12s ease, background-color 0.12s ease, color 0.12s ease;
}
.branch-tab:hover .branch-tab-delete,
.branch-tab.is-viewing .branch-tab-delete,
.branch-tab-delete:focus-visible {
  opacity: 0.75;
}
.branch-tab-delete:hover {
  background: rgba(var(--v-theme-error), 0.16);
  color: rgb(var(--v-theme-error));
  opacity: 1;
}
.branch-tab-name {
  max-width: 148px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.branch-tab-count {
  min-width: 17px;
  padding: 1px 5px;
  border-radius: 999px;
  background: rgba(var(--v-theme-on-surface), 0.07);
  color: var(--alice-subtle);
  font-size: 9.5px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.branch-tab.is-viewing .branch-tab-count {
  background: rgba(var(--v-theme-primary), 0.16);
  color: rgb(var(--v-theme-primary));
}
.branch-tab-active {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: rgb(var(--v-theme-success));
  box-shadow: 0 0 0 2px rgba(var(--v-theme-success), 0.16);
  flex-shrink: 0;
}
.branch-activate-btn {
  flex-shrink: 0;
}
.delete-branch-list {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  max-height: 160px;
  overflow-y: auto;
  font-size: 10.5px;
  color: var(--alice-subtle);
  line-height: 1.8;
}
@media (max-width: 720px) {
  .branch-tabs-bar {
    flex-wrap: wrap;
  }
  .branch-tabs-label {
    display: none;
  }
  .branch-tabs-main {
    width: 100%;
  }
}
</style>
