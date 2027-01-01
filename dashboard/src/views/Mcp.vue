<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">MCP 服务</h2>
        <div class="page-subtitle">
          管理 stdio / Streamable-HTTP / SSE MCP Server，查看连接状态与工具列表
        </div>
      </div>
      <div class="d-flex ga-2 align-center">
        <v-btn variant="tonal" prepend-icon="mdi-file-refresh-outline" :loading="refreshing" @click="refresh">
          重载配置
        </v-btn>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">新增 MCP Server</v-btn>
      </div>
    </div>

    <div class="mcp-summary">
      <div class="dashboard-pill">
        <v-icon size="16" color="primary">mdi-server-network</v-icon>
        <span>服务总数 <strong>{{ rows.length }}</strong></span>
      </div>
      <div class="dashboard-pill">
        <v-icon size="16" color="success">mdi-check-circle-outline</v-icon>
        <span>已连接 <strong>{{ readyCount }}</strong></span>
      </div>
      <div class="dashboard-pill">
        <v-icon size="16" color="secondary">mdi-wrench-outline</v-icon>
        <span>可用工具 <strong>{{ totalTools }}</strong></span>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <v-skeleton-loader v-if="loading" type="card" />

    <div v-else-if="!rows.length" class="section-card mcp-empty">
      <div class="mcp-empty-icon">
        <v-icon size="28" color="primary">mdi-connection</v-icon>
      </div>
      <div class="text-h6 font-weight-semibold mt-3">还没有配置 MCP 服务</div>
      <div class="page-subtitle mt-1" style="text-align: center">
        添加 stdio 命令或 Streamable-HTTP 地址后，会自动发现工具并暴露给 Agent 使用
      </div>
      <v-btn color="primary" prepend-icon="mdi-plus" class="mt-4" @click="openCreate">
        新增 MCP Server
      </v-btn>
    </div>

    <div v-else class="mcp-grid">
      <v-card v-for="row in rows" :key="row.id" class="section-card mcp-card">
        <div class="mcp-card-head">
          <div class="mcp-card-title">
            <div class="mcp-icon">
              <v-icon size="20">{{ transportIcon(row.transport) }}</v-icon>
            </div>
            <div style="min-width: 0">
              <div class="d-flex align-center ga-2 flex-wrap">
                <span class="mcp-name">{{ row.name || row.id }}</span>
                <v-chip size="x-small" variant="tonal">{{ transportLabel(row.transport) }}</v-chip>
              </div>
              <div class="mcp-id mono">{{ row.id }}</div>
            </div>
          </div>
          <v-chip size="small" :color="stateColor(row.state)" variant="tonal">
            <v-icon v-if="row.state === 'connecting'" size="12" start class="spin">mdi-loading</v-icon>
            {{ stateLabel(row.state) }}
          </v-chip>
        </div>

        <div class="mcp-card-body">
          <div class="mcp-endpoint mono" :title="row.endpoint">{{ row.endpoint || '（未配置命令或地址）' }}</div>

          <div v-if="row.error" class="mcp-error">
            <v-icon size="15">mdi-alert-circle-outline</v-icon>
            <span>{{ row.error }}</span>
          </div>

          <div v-if="row.tools.length" class="mcp-tools-preview">
            <div class="d-flex justify-space-between align-center mb-2">
              <span class="mcp-section-label">工具 · {{ row.tools.length }}</span>
              <v-btn size="x-small" variant="text" color="primary" @click="openTools(row)">
                查看全部
                <v-icon end size="14">mdi-chevron-right</v-icon>
              </v-btn>
            </div>
            <div class="d-flex flex-wrap ga-2">
              <v-chip
                v-for="tool in row.tools.slice(0, 4)"
                :key="tool.name"
                size="small"
                variant="tonal"
                color="primary"
                :title="tool.description"
              >
                {{ tool.name }}
              </v-chip>
              <v-chip v-if="row.tools.length > 4" size="small" variant="text">
                +{{ row.tools.length - 4 }}
              </v-chip>
            </div>
          </div>
          <div v-else class="mcp-no-tools">尚未发现工具</div>

          <div
            v-if="testResults[row.id]"
            class="mcp-test-result"
            :class="testResults[row.id].state === 'ready' ? 'is-success' : 'is-error'"
          >
            <v-icon size="15">
              {{ testResults[row.id].state === 'ready' ? 'mdi-check-circle-outline' : 'mdi-alert-circle-outline' }}
            </v-icon>
            <span v-if="testResults[row.id].state === 'ready'">
              测试通过 · {{ testResults[row.id].latency }} ms ·
              {{ testResults[row.id].tools?.length || 0 }} 个工具
            </span>
            <span v-else>测试失败：{{ testResults[row.id].error || '未知错误' }}</span>
          </div>
        </div>

        <div class="mcp-card-footer">
          <v-btn
            size="small"
            variant="tonal"
            prepend-icon="mdi-connection"
            :loading="testingId === row.id"
            @click="testServer(row)"
          >
            测试连接
          </v-btn>
          <v-btn size="small" variant="text" prepend-icon="mdi-eye-outline" @click="openTools(row)">
            工具
          </v-btn>
          <v-spacer />
          <v-btn size="small" variant="text" prepend-icon="mdi-pencil-outline" @click="openEdit(row)">
            编辑
          </v-btn>
          <v-btn size="small" variant="text" color="error" @click="askDelete(row)">删除</v-btn>
        </div>
      </v-card>
    </div>

    <!-- 工具详情 -->
    <v-dialog v-model="toolsDialog" max-width="860">
      <v-card class="pa-6 d-flex flex-column" style="max-height: 86vh">
        <div class="d-flex justify-space-between align-center mb-3">
          <div>
            <div class="text-h6 font-weight-semibold">{{ activeServer?.name || activeServer?.id }}</div>
            <div class="field-hint">
              MCP Server · {{ activeServer?.id }} · 共 {{ activeTools.length }} 个工具
            </div>
          </div>
          <v-btn icon variant="text" size="small" @click="toolsDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>

        <v-text-field
          v-model="toolSearch"
          placeholder="搜索工具名称或描述"
          prepend-inner-icon="mdi-magnify"
          hide-details
          clearable
          class="mb-3"
        />

        <div class="mcp-tool-list">
          <div v-for="tool in filteredTools" :key="tool.name" class="mcp-tool-row">
            <div class="d-flex justify-space-between align-start ga-3">
              <div style="min-width: 0">
                <span class="mono font-weight-semibold text-body-2">{{ tool.name }}</span>
                <div class="mcp-tool-desc">{{ tool.description || '（无描述）' }}</div>
              </div>
              <v-btn size="x-small" variant="text" @click="toggleToolParams(tool.name)">
                {{ expandedTool === tool.name ? '收起参数' : '参数' }}
              </v-btn>
            </div>
            <pre v-if="expandedTool === tool.name" class="mcp-params">{{ JSON.stringify(tool.parameters || {}, null, 2) }}</pre>
          </div>
          <div v-if="!filteredTools.length" class="text-center muted text-caption py-8">
            没有匹配的工具
          </div>
        </div>
      </v-card>
    </v-dialog>

    <!-- 新增/编辑 -->
    <v-dialog v-model="editDialog" max-width="780">
      <v-card class="pa-6 d-flex flex-column" style="max-height: 88vh">
        <div class="d-flex justify-space-between align-center mb-3">
          <div>
            <div class="text-h6 font-weight-semibold">
              {{ editingId ? `编辑 ${editingId}` : '新增 MCP Server' }}
            </div>
            <div class="field-hint">保存后会自动重载配置并尝试连接，发现到的工具自动暴露给 Agent</div>
          </div>
          <v-btn icon variant="text" size="small" @click="editDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>

        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>

        <div class="mcp-edit-scroll">
          <div class="config-form">
            <SchemaForm
              v-if="formFields.length"
              v-model="form"
              :fields="formFields"
              :errors="formFieldErrors"
            />
          </div>

          <div
            v-if="formTestResult"
            class="mcp-test-result mt-3"
            :class="formTestResult.state === 'ready' ? 'is-success' : 'is-error'"
          >
            <v-icon size="15">
              {{ formTestResult.state === 'ready' ? 'mdi-check-circle-outline' : 'mdi-alert-circle-outline' }}
            </v-icon>
            <span v-if="formTestResult.state === 'ready'">
              连接成功，发现 {{ formTestResult.tools?.length || 0 }} 个工具
            </span>
            <span v-else>连接失败：{{ formTestResult.error || '未知错误' }}</span>
          </div>
        </div>

        <div class="d-flex align-center ga-2 mt-4">
          <v-btn
            variant="tonal"
            prepend-icon="mdi-connection"
            :loading="formTesting"
            :disabled="!form.command && !form.url"
            @click="testForm"
          >
            测试当前配置
          </v-btn>
          <v-spacer />
          <v-btn variant="text" @click="editDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="saving" @click="saveServer">保存</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <ConfirmDialog
      v-model="deleteDialog"
      title="删除 MCP Server"
      :message="`确认删除 MCP Server「${deleteTarget?.name || deleteTarget?.id || ''}」？`"
      :detail="deleteTarget?.id"
      :loading="deleting"
      @confirm="confirmDelete"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPost, ApiError } from '@/api/client'
import ConfirmDialog from '@/components/common/ConfirmDialog.vue'
import { mcpStateColor as stateColor, mcpStateLabel as stateLabel } from '@/utils/status'
import SchemaForm from '@/components/schema-form/SchemaForm.vue'
import type { FieldSchema } from '@/stores/meta'
import { useMetaStore } from '@/stores/meta'
import { useUiStore } from '@/stores/ui'
import { cloneDeep } from '@/utils/schema'

interface McpToolInfo {
  name: string
  description?: string
  parameters?: Record<string, any>
}

interface McpServerStatus {
  id: string
  name?: string
  transport: string
  state: string
  error?: string
  tools?: McpToolInfo[]
  enabled?: boolean
}

interface McpServerConfig {
  id: string
  name?: string
  transport?: string
  command?: string
  args?: string[]
  env?: Record<string, any>
  url?: string
  headers?: Record<string, any>
  enabled?: boolean
  timeout?: number
}

interface TestResult {
  state: string
  error?: string
  tools?: McpToolInfo[]
  latency?: number
}

const meta = useMetaStore()
const ui = useUiStore()

const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const configs = ref<McpServerConfig[]>([])
const statuses = ref<McpServerStatus[]>([])
const testingId = ref('')
const testResults = reactive<Record<string, TestResult>>({})

const toolsDialog = ref(false)
const activeServer = ref<Row | null>(null)
const toolSearch = ref('')
const expandedTool = ref('')

const editDialog = ref(false)
const editingId = ref('')
const form = ref<Record<string, any>>({})
const saving = ref(false)
const formTesting = ref(false)
const formError = ref('')
const formFieldErrors = ref<Array<{ field: string; message: string }>>([])
const formTestResult = ref<TestResult | null>(null)
const deleteDialog = ref(false)
const deleteTarget = ref<Row | null>(null)
const deleting = ref(false)

interface Row extends McpServerStatus {
  endpoint: string
  config: McpServerConfig | null
  tools: McpToolInfo[]
}

const configMap = computed(() => {
  const map: Record<string, McpServerConfig> = {}
  for (const cfg of configs.value) map[cfg.id] = cfg
  return map
})

const rows = computed<Row[]>(() => {
  return statuses.value.map((status) => {
    const cfg = configMap.value[status.id] || null
    const transport = cfg?.transport || status.transport || 'stdio'
    const endpoint = cfg
      ? transport === 'stdio'
        ? [cfg.command, ...(cfg.args || [])].filter(Boolean).join(' ')
        : cfg.url || ''
      : ''
    return {
      ...status,
      config: cfg,
      transport,
      endpoint,
      tools: status.tools || [],
    }
  })
})

const readyCount = computed(() => rows.value.filter((r) => r.state === 'ready').length)
const totalTools = computed(() => rows.value.reduce((sum, r) => sum + r.tools.length, 0))

const activeTools = computed(() => activeServer.value?.tools || [])
const filteredTools = computed(() => {
  const q = toolSearch.value.trim().toLowerCase()
  if (!q) return activeTools.value
  return activeTools.value.filter(
    (t) => t.name.toLowerCase().includes(q) || (t.description || '').toLowerCase().includes(q),
  )
})

const sourceFields = computed<FieldSchema[]>(() => {
  const field = meta.schemas.mcp?.fields?.find((f) => f.key === 'servers')
  return field?.item_fields || []
})
const formFields = computed(() =>
  editingId.value ? sourceFields.value.filter((f) => f.key !== 'id') : sourceFields.value,
)

function transportIcon(transport: string) {
  if (transport === 'stdio') return 'mdi-console'
  if (transport === 'sse') return 'mdi-broadcast'
  return 'mdi-web'
}

function transportLabel(transport: string) {
  if (transport === 'stdio') return 'stdio'
  if (transport === 'sse') return 'SSE'
  return 'Streamable-HTTP'
}

let pollTimer: number | undefined

async function load(silent = false) {
  if (!silent) loading.value = true
  if (!silent) error.value = ''
  try {
    await meta.ensureLoaded()
    const [cfgRes, statusRes] = await Promise.all([
      apiGet<McpServerConfig[]>('/mcp/servers'),
      apiGet<McpServerStatus[]>('/mcp/status'),
    ])
    configs.value = cfgRes
    statuses.value = statusRes
  } catch (err) {
    if (!silent) error.value = err instanceof Error ? err.message : String(err)
  } finally {
    if (!silent) loading.value = false
  }
}

async function refresh() {
  refreshing.value = true
  error.value = ''
  try {
    await apiPost('/mcp/refresh')
    await load()
    ui.notify('已从磁盘重载配置并刷新 MCP 状态')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    refreshing.value = false
  }
}

async function testServer(row: Row) {
  testingId.value = row.id
  const started = performance.now()
  try {
    const res = await apiPost<McpServerStatus>('/mcp/test', {
      server_id: row.id,
      timeout: 10,
    })
    const latency = Math.round(performance.now() - started)
    testResults[row.id] = {
      state: res.state,
      error: res.error,
      tools: res.tools,
      latency,
    }
    if (res.state === 'ready') {
      ui.notify(`连接成功：${row.name || row.id}（${res.tools?.length || 0} 个工具）`)
    } else {
      ui.notify(`连接失败：${res.error || '未知错误'}`, 'error')
    }
  } catch (err) {
    testResults[row.id] = {
      state: 'error',
      error: err instanceof Error ? err.message : String(err),
    }
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    testingId.value = ''
  }
}

function openTools(row: Row) {
  activeServer.value = row
  toolSearch.value = ''
  expandedTool.value = ''
  toolsDialog.value = true
}

function toggleToolParams(name: string) {
  expandedTool.value = expandedTool.value === name ? '' : name
}

function defaultsForServer() {
  const data: Record<string, any> = {}
  for (const field of sourceFields.value) {
    data[field.key] =
      field.default !== undefined
        ? cloneDeep(field.default)
        : field.type === 'bool'
          ? false
          : field.type === 'dict'
            ? {}
            : field.type === 'list'
              ? []
              : field.type === 'int' || field.type === 'float'
                ? 0
                : ''
  }
  data.transport = 'stdio'
  data.enabled = true
  data.timeout = 30
  return data
}

function openCreate() {
  editingId.value = ''
  form.value = defaultsForServer()
  formError.value = ''
  formFieldErrors.value = []
  formTestResult.value = null
  editDialog.value = true
}

function openEdit(row: Row) {
  const cfg = row.config || { id: row.id, transport: row.transport }
  const data = { ...defaultsForServer(), ...cloneDeep(cfg) }
  let transport = String(data.transport || 'stdio').toLowerCase().replace('-', '_')
  if (transport === 'http' || transport === 'streamablehttp') transport = 'streamable_http'
  data.transport = transport
  editingId.value = row.id
  form.value = data
  formError.value = ''
  formFieldErrors.value = []
  formTestResult.value = null
  editDialog.value = true
}

async function testForm() {
  formTesting.value = true
  formTestResult.value = null
  const started = performance.now()
  try {
    const res = await apiPost<McpServerStatus>('/mcp/test', {
      server: form.value,
      timeout: 10,
    })
    formTestResult.value = {
      state: res.state,
      error: res.error,
      tools: res.tools,
      latency: Math.round(performance.now() - started),
    }
  } catch (err) {
    formTestResult.value = {
      state: 'error',
      error: err instanceof Error ? err.message : String(err),
    }
  } finally {
    formTesting.value = false
  }
}

async function saveServer() {
  saving.value = true
  formError.value = ''
  formFieldErrors.value = []
  try {
    const payload = { ...form.value }
    if (editingId.value) payload.id = editingId.value
    if (!String(payload.id || '').trim()) {
      formError.value = '请填写 MCP Server ID'
      saving.value = false
      return
    }
    await apiPost('/mcp/servers', payload)
    editDialog.value = false
    ui.notify('MCP Server 已保存并重载')
    await load()
  } catch (err) {
    if (err instanceof ApiError && err.code === 'validation_error' && Array.isArray(err.details)) {
      formFieldErrors.value = err.details as Array<{ field: string; message: string }>
      formError.value = '配置校验失败，请检查标红字段'
    } else {
      formError.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    saving.value = false
  }
}

function askDelete(row: Row) {
  deleteTarget.value = row
  deleteDialog.value = true
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await apiDelete(`/mcp/servers/${encodeURIComponent(deleteTarget.value.id)}`)
    deleteDialog.value = false
    deleteTarget.value = null
    ui.notify('MCP Server 已删除')
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  void load()
  pollTimer = window.setInterval(() => {
    if (!testingId.value && !saving.value) void load(true)
  }, 4000)
})

onUnmounted(() => {
  if (pollTimer) window.clearInterval(pollTimer)
})
</script>

<style scoped>
.mcp-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 20px;
}
.mcp-summary strong {
  color: rgb(var(--v-theme-on-surface));
  font-weight: 600;
}
.mcp-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 24px;
}
.mcp-empty-icon {
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border-radius: 16px;
  background: var(--alice-soft);
}
.mcp-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.mcp-card {
  display: flex;
  flex-direction: column;
  margin-bottom: 0 !important;
  overflow: hidden;
}
.mcp-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 18px 20px 14px;
}
.mcp-card-title {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.mcp-icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: var(--alice-soft);
  color: rgb(var(--v-theme-primary));
  flex-shrink: 0;
}
.mcp-name {
  font-size: 1rem;
  font-weight: 600;
  color: rgb(var(--v-theme-on-surface));
  line-height: 1.3;
}
.mcp-id {
  margin-top: 2px;
  color: var(--alice-subtle);
  font-size: 12px;
}
.mcp-card-body {
  padding: 0 20px 14px;
  flex: 1;
}
.mcp-endpoint {
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: var(--alice-muted);
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-bottom: 12px;
}
.mcp-error {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-bottom: 12px;
  padding: 8px 10px;
  border-radius: 10px;
  background: rgba(var(--v-theme-error), 0.08);
  color: rgb(var(--v-theme-error));
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
}
.mcp-section-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--alice-muted);
}
.mcp-no-tools {
  color: var(--alice-subtle);
  font-size: 12px;
  padding: 6px 0;
}
.mcp-test-result {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 12px;
  padding: 8px 10px;
  border-radius: 10px;
  font-size: 12px;
}
.mcp-test-result.is-success {
  background: rgba(var(--v-theme-success), 0.1);
  color: rgb(var(--v-theme-success));
}
.mcp-test-result.is-error {
  background: rgba(var(--v-theme-error), 0.08);
  color: rgb(var(--v-theme-error));
}
.mcp-card-footer {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 16px;
  border-top: 1px solid var(--alice-border);
  background: rgba(var(--v-theme-on-surface), 0.02);
}
.mcp-tool-list {
  overflow-y: auto;
  max-height: 56vh;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.mcp-tool-row {
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
}
.mcp-tool-desc {
  margin-top: 4px;
  color: var(--alice-muted);
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.mcp-params {
  margin: 10px 0 0;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 240px;
  overflow-y: auto;
}
.mcp-edit-scroll {
  overflow-y: auto;
  flex: 1;
  border-top: 1px solid var(--alice-border);
  border-bottom: 1px solid var(--alice-border);
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}
@media (max-width: 960px) {
  .mcp-grid {
    grid-template-columns: 1fr;
  }
}
</style>
