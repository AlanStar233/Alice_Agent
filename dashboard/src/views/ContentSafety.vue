<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">内容安全</h2>
        <div class="page-subtitle">
          入站消息内容审核：关键词、正则、长度限制与可选模型审核，支持拦截或仅告警
        </div>
      </div>
      <div class="d-flex align-center ga-2 flex-wrap">
        <div class="dashboard-pill">
          <span class="live-dot" :class="{ 'live-dot--on': connected }"></span>
          <span>{{ connected ? '实时更新中' : '自动轮询中' }} · {{ lastUpdated || '--:--:--' }}</span>
        </div>
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loadingLogs" @click="loadLogs()">
          刷新
        </v-btn>
      </div>
    </div>

    <AgentPolicyConfig
      section-key="content_safety"
      :field-suggestions="{ llm_model_id: modelOptions }"
      scope-hint="可为不同机器人实例配置不同的关键词、正则、拦截动作与模型审核策略"
    />

    <v-card class="section-card pa-5">
      <div class="d-flex justify-space-between align-center mb-3 flex-wrap ga-2">
        <div>
          <h3 class="text-h6 m-0">最近审核记录</h3>
          <div class="field-hint">来自审计日志的安全拦截与告警事件，实时更新并显示最近 50 条</div>
        </div>
        <v-btn size="small" variant="text" to="/security">查看全部审计</v-btn>
      </div>
      <v-alert v-if="logError" type="error" variant="tonal" density="compact" class="mb-3">
        {{ logError }}
      </v-alert>
      <v-table density="compact">
        <thead>
          <tr>
            <th style="width: 175px">时间</th>
            <th style="width: 130px">动作</th>
            <th style="width: 180px">目标</th>
            <th>原因</th>
            <th style="width: 220px">消息摘录</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in logs" :key="row.id">
            <td class="text-caption mono">{{ formatDateTime(row.ts) }}</td>
            <td>
              <v-chip
                size="small"
                :color="row.action.includes('blocked') ? 'error' : 'warning'"
                variant="tonal"
              >
                {{ row.action.includes('blocked') ? '拦截' : '告警' }}
              </v-chip>
            </td>
            <td>
              <template v-if="targetAlias(row)">
                <div class="font-weight-medium">{{ targetAlias(row) }}</div>
                <div class="mono text-caption muted">{{ row.target || '-' }}</div>
              </template>
              <span v-else class="mono text-caption">{{ row.target || '-' }}</span>
            </td>
            <td class="text-caption">
              {{ detailReason(row) }}
              <div v-if="detailMatches(row)" class="text-caption muted mono">
                {{ detailMatches(row) }}
              </div>
            </td>
            <td class="text-caption" :title="detailText(row)">{{ detailText(row) }}</td>
          </tr>
          <tr v-if="!logs.length">
            <td colspan="5" class="text-center muted py-6">暂无内容安全事件</td>
          </tr>
        </tbody>
      </v-table>
    </v-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import AgentPolicyConfig from '@/components/common/AgentPolicyConfig.vue'
import { formatDateTime, formatTimeOnly } from '@/utils/time'

interface AuditRow {
  id: number
  ts: number
  action: string
  target: string
  detail: Record<string, any>
}

const logs = ref<AuditRow[]>([])
const loadingLogs = ref(false)
const logError = ref('')
const lastUpdated = ref('')
const connected = ref(false)
const aliases = ref<Record<string, string>>({})
const modelOptions = ref<Array<{ title: string; value: string; subtitle?: string }>>([])
let source: EventSource | null = null
let reloadTimer: number | undefined
let pollTimer: number | undefined
let logInFlight = false

function detailReason(row: AuditRow) {
  const detail = row.detail || {}
  const reason = String(detail.reason || '')
  const category = String(detail.category || '')
  return category ? `[${category}] ${reason}` : reason || '-'
}

function detailMatches(row: AuditRow) {
  const matches = row.detail?.matches
  if (!Array.isArray(matches)) return ''
  return matches
    .map((item: any) => String(item.pattern || item.kind || ''))
    .filter(Boolean)
    .join(' / ')
}

function detailText(row: AuditRow) {
  return String(row.detail?.text || '')
}

function targetAlias(row: AuditRow) {
  const detail = row.detail || {}
  const aliasMap = aliases.value || {}
  const senderId = String(detail.sender_id || row.target || '')
  const umo = String(detail.umo || '')
  const parts = umo.split(':')
  const senderUmo = parts.length >= 4 ? `${parts[0]}:${parts[1]}:friend:${senderId}` : ''
  return (
    String(detail.sender_alias || '') ||
    aliasMap[senderUmo] ||
    String(detail.umo_alias || '') ||
    aliasMap[umo] ||
    aliasMap[row.target] ||
    ''
  )
}

async function loadAliases() {
  try {
    aliases.value = await apiGet<Record<string, string>>('/aliases')
  } catch {
    aliases.value = {}
  }
}

async function loadLogs(silent = false) {
  if (logInFlight) return
  logInFlight = true
  if (!silent) loadingLogs.value = true
  if (!silent) logError.value = ''
  try {
    const res = await apiGet<{ items: AuditRow[]; total: number }>('/audit', {
      action: 'content_safety',
      limit: 50,
    })
    logs.value = res.items || []
    lastUpdated.value = formatTimeOnly(Date.now() / 1000)
    logError.value = ''
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err)
    if (!silent) logError.value = message
  } finally {
    logInFlight = false
    if (!silent) loadingLogs.value = false
  }
}

function scheduleReload(delay = 200) {
  if (reloadTimer) window.clearTimeout(reloadTimer)
  reloadTimer = window.setTimeout(() => {
    reloadTimer = undefined
    void loadLogs(true)
  }, delay)
}

function connectSse() {
  source = new EventSource('/api/v1/stream/events')
  source.onopen = () => {
    connected.value = true
    scheduleReload(0)
  }
  source.onerror = () => {
    connected.value = false
  }
  source.onmessage = (msg) => {
    try {
      const payload = JSON.parse(msg.data)
      const topic = String(payload.topic || '')
      if (topic === 'content_safety') {
        scheduleReload(100)
      } else if (topic === 'config_changed' && payload.data?.section === 'content_safety') {
        scheduleReload(100)
      } else if (topic === 'heartbeat') {
        connected.value = true
      }
    } catch {
      // Ignore malformed heartbeats.
    }
  }
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') scheduleReload(0)
}

async function loadModels() {
  try {
    const res = await apiGet<{
      models?: Array<{ id: string; model?: string; enable?: boolean; model_type?: string }>
    }>('/providers')
    modelOptions.value = (res.models || [])
      .filter((model) => model.enable !== false && (!model.model_type || model.model_type === 'chat'))
      .map((model) => ({ title: model.id, value: model.id, subtitle: model.model || '' }))
  } catch {
    modelOptions.value = []
  }
}

onMounted(() => {
  void loadLogs()
  void loadAliases()
  void loadModels()
  connectSse()
  pollTimer = window.setInterval(() => {
    if (document.visibilityState === 'visible') void loadLogs(true)
  }, 10000)
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onUnmounted(() => {
  if (reloadTimer) window.clearTimeout(reloadTimer)
  if (pollTimer) window.clearInterval(pollTimer)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  source?.close()
})
</script>

<style scoped>
.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: rgba(var(--v-theme-on-surface), 0.28);
}
.live-dot--on {
  background: rgb(var(--v-theme-success));
  box-shadow: 0 0 0 3px rgba(var(--v-theme-success), 0.16);
}
</style>
