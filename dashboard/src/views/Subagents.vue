<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">子代理</h2>
        <div class="page-subtitle">
          配置可被主 Agent 委派的子代理；管理员也可以在对话中直接让 Agent 创建子代理
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">新建子代理</v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <v-card class="section-card subagents-settings-card mb-4">
      <div class="config-form">
        <div class="config-row">
          <div class="property-info">
            <div class="property-name">启用多 Agent / 子代理</div>
            <div class="property-hint">
              开启后主 Agent 会在 System Prompt 中看到可用子代理，并可通过 delegate_to_subagent 委派独立子任务
            </div>
          </div>
          <div class="config-input config-input--switch">
            <v-switch
              :model-value="configValues.enabled"
              :loading="savingSettings"
              hide-details
              @update:model-value="setEnabled"
            />
          </div>
        </div>
        <div class="config-row">
          <div class="property-info">
            <div class="property-name">最大委派深度</div>
            <div class="property-hint">
              1 表示子代理不能再继续委派其他子代理；最大为 3
            </div>
          </div>
          <div class="config-input depth-input">
            <v-text-field
              :model-value="configValues.max_depth"
              type="number"
              min="1"
              max="3"
              variant="outlined"
              density="comfortable"
              hide-details
              @update:model-value="setMaxDepth"
            />
          </div>
        </div>
      </div>
    </v-card>

    <div class="section-head-row">
      <div>
        <div class="dashboard-section-title">子代理列表</div>
        <div class="section-subtitle">
          主 Agent 根据描述和任务决定委派；子代理不会继承当前对话历史，也不会修改记忆或会话别名
        </div>
      </div>
      <span class="text-caption muted">{{ subagents.length }} 个子代理</span>
    </div>

    <v-card class="section-card">
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>子代理</th>
            <th>模型与策略</th>
            <th>工具权限</th>
            <th style="width: 100px">状态</th>
            <th style="width: 250px" />
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in subagents" :key="item.id">
            <td>
              <div class="d-flex align-center ga-2 flex-wrap">
                <span class="font-weight-medium">{{ item.name || item.id }}</span>
                <v-chip size="x-small" variant="tonal" color="primary" class="mono">
                  {{ item.id }}
                </v-chip>
              </div>
              <div v-if="item.description" class="text-caption muted mt-1">
                {{ item.description }}
              </div>
            </td>
            <td>
              <div class="text-caption">{{ item.model_id || '继承当前模型' }}</div>
              <div class="text-caption muted mt-1">
                步数 {{ item.max_steps || 4 }} · 思考
                {{ item.thinking_level && item.thinking_level !== 'inherit' ? item.thinking_level : '继承' }}
                · 结果上限
                {{ Number(item.tool_result_max_chars ?? -1) >= 0 ? item.tool_result_max_chars : '继承' }}
              </div>
            </td>
            <td>
              <div class="d-flex flex-wrap ga-1">
                <v-chip
                  v-if="!item.allowed_tools?.length"
                  size="x-small"
                  variant="tonal"
                >
                  全部可用（除禁用）
                </v-chip>
                <v-chip
                  v-else
                  size="x-small"
                  variant="tonal"
                  color="primary"
                  :title="item.allowed_tools.join('、')"
                >
                  允许 {{ item.allowed_tools.length }} 项
                </v-chip>
                <v-chip
                  v-if="item.denied_tools?.length"
                  size="x-small"
                  variant="tonal"
                  color="error"
                  :title="item.denied_tools.join('、')"
                >
                  禁用 {{ item.denied_tools.length }} 项
                </v-chip>
              </div>
            </td>
            <td>
              <v-chip
                size="small"
                :color="item.enabled !== false ? 'success' : 'default'"
                variant="tonal"
              >
                {{ item.enabled !== false ? '已启用' : '已禁用' }}
              </v-chip>
            </td>
            <td class="text-right">
              <div class="table-actions">
                <v-btn
                  size="small"
                  :color="item.enabled !== false ? 'warning' : 'success'"
                  variant="tonal"
                  :disabled="saving"
                  @click="toggleSubagent(item)"
                >
                  {{ item.enabled !== false ? '禁用' : '启用' }}
                </v-btn>
                <v-btn
                  size="small"
                  color="primary"
                  variant="tonal"
                  prepend-icon="mdi-pencil-outline"
                  @click="openEdit(item)"
                >
                  编辑
                </v-btn>
                <v-btn
                  size="small"
                  color="error"
                  variant="tonal"
                  prepend-icon="mdi-delete-outline"
                  @click="deleteTarget = item"
                >
                  删除
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!subagents.length && !loading">
            <td colspan="5" class="text-center muted py-10">
              还没有子代理，点击右上角「新建子代理」创建第一个子代理
            </td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <div class="section-head-row subagent-sessions-head">
      <div>
        <div class="dashboard-section-title">子代理会话</div>
        <div class="section-subtitle">
          运行中的子代理会实时产生独立会话；打开后可实时监看输出、工具调用与 Trace
        </div>
      </div>
      <span class="text-caption muted">{{ subagentSessions.length }} 个会话</span>
    </div>
    <v-card class="section-card mb-4">
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>子代理</th>
            <th>任务 / 会话</th>
            <th style="width: 110px">状态</th>
            <th style="width: 190px">更新时间</th>
            <th style="width: 150px" />
          </tr>
        </thead>
        <tbody>
          <tr v-for="session in subagentSessions" :key="session.id">
            <td>
              <div class="font-weight-medium">{{ session.adapter_id }}</div>
              <div class="text-caption muted mono">{{ session.id }}</div>
            </td>
            <td>
              <div class="font-weight-medium">{{ session.title || session.umo }}</div>
              <div class="text-caption muted mono session-umo">{{ session.umo }}</div>
            </td>
            <td>
              <v-chip
                size="small"
                :color="runningSessionIds[session.id] ? 'warning' : 'success'"
                variant="tonal"
              >
                {{ runningSessionIds[session.id] ? '运行中' : '已结束' }}
              </v-chip>
            </td>
            <td class="text-caption">{{ formatDateTime(session.updated_at) }}</td>
            <td class="text-right">
              <v-btn
                size="small"
                color="primary"
                variant="tonal"
                prepend-icon="mdi-monitor-eye"
                @click="openSubagentSession(session.id)"
              >
                打开监看
              </v-btn>
            </td>
          </tr>
          <tr v-if="!subagentSessions.length">
            <td colspan="5" class="text-center muted py-8">
              还没有子代理会话；主 Agent 委派任务后这里会出现实时会话
            </td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <v-dialog v-model="dialog" max-width="760" scrollable>
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div class="text-h6 font-weight-semibold">
            {{ editingId ? '编辑子代理' : '新建子代理' }}
          </div>
          <v-btn icon variant="text" size="small" @click="dialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>
        <v-row dense>
          <v-col cols="12" md="5">
            <v-text-field
              v-model="form.id"
              label="子代理 ID"
              placeholder="subagent-1"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
              :disabled="Boolean(editingId)"
            />
          </v-col>
          <v-col cols="12" md="7">
            <v-text-field
              v-model="form.name"
              label="显示名称"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12">
            <v-text-field
              v-model="form.description"
              label="职责描述（主 Agent 根据描述决定何时委派）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.model_id"
              :items="modelOptions"
              item-title="title"
              item-value="value"
              :return-object="false"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="模型（留空继承当前模型）"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              class="mb-3"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-combobox>
          </v-col>
          <v-col cols="12" md="3">
            <v-text-field
              v-model.number="form.max_steps"
              type="number"
              min="1"
              max="16"
              label="最大工具步数"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="3">
            <v-select
              v-model="form.thinking_level"
              :items="thinkingOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="思考等级"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.allowed_tools"
              :items="toolNames"
              label="允许的工具（可多选，留空=除禁用外全部）"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              variant="outlined"
              density="comfortable"
              hide-details
              multiple
              chips
              closable-chips
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.denied_tools"
              :items="toolNames"
              label="禁用的工具（可多选）"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              variant="outlined"
              density="comfortable"
              hide-details
              multiple
              chips
              closable-chips
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model.number="form.tool_result_max_chars"
              type="number"
              min="-1"
              max="500000"
              label="工具结果最大字符数（-1 继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12">
            <v-textarea
              v-model="form.system_prompt"
              label="专属 System Prompt（留空自动使用名称与职责描述）"
              variant="outlined"
              density="comfortable"
              hide-details
              rows="4"
              auto-grow
              class="mb-3"
            />
          </v-col>
        </v-row>
        <div class="d-flex justify-space-between align-center mt-3">
          <v-switch v-model="form.enabled" label="启用该子代理" hide-details />
          <div class="d-flex ga-2">
            <v-btn variant="text" @click="dialog = false">取消</v-btn>
            <v-btn color="primary" :loading="saving" @click="saveSubagent">保存子代理</v-btn>
          </div>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog :model-value="Boolean(deleteTarget)" max-width="440">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">删除子代理</div>
        <div class="text-body-2 muted mb-4">
          确认删除「{{ deleteTarget?.name || deleteTarget?.id }}」？
        </div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="deleteTarget = null">取消</v-btn>
          <v-btn color="error" :loading="saving" @click="confirmDelete">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiGet, apiPut } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/time'

interface SubagentItem {
  id: string
  name?: string
  description?: string
  enabled?: boolean
  model_id?: string
  system_prompt?: string
  allowed_tools?: string[]
  denied_tools?: string[]
  max_steps?: number
  tool_result_max_chars?: number
  thinking_level?: string
}

interface SubagentsConfig {
  enabled: boolean
  max_depth: number
  subagents: SubagentItem[]
}

interface SelectOption {
  title: string
  value: string
  subtitle?: string
}

interface SubagentSession {
  id: string
  umo: string
  platform: string
  adapter_id: string
  title?: string
  updated_at: number
}

const router = useRouter()
const ui = useUiStore()
const subagentSessions = ref<SubagentSession[]>([])
const runningSessionIds = ref<Record<string, boolean>>({})
let eventSource: EventSource | null = null
let sessionRefreshTimer: number | undefined
const loading = ref(true)
const saving = ref(false)
const savingSettings = ref(false)
const error = ref('')
const configValues = ref<SubagentsConfig>({ enabled: true, max_depth: 1, subagents: [] })
const modelOptions = ref<SelectOption[]>([])
const toolNames = ref<string[]>([])
const dialog = ref(false)
const editingId = ref('')
const formError = ref('')
const deleteTarget = ref<SubagentItem | null>(null)

const form = reactive({
  id: '',
  name: '',
  description: '',
  enabled: true,
  model_id: '',
  system_prompt: '',
  allowed_tools: [] as string[],
  denied_tools: [] as string[],
  max_steps: 4,
  tool_result_max_chars: -1,
  thinking_level: 'inherit',
})

const thinkingOptions = [
  { title: '继承', value: 'inherit' },
  { title: 'auto', value: 'auto' },
  { title: 'low', value: 'low' },
  { title: 'medium', value: 'medium' },
  { title: 'high', value: 'high' },
]

const subagents = computed(() => configValues.value.subagents || [])

function normalizeConfig(raw: Partial<SubagentsConfig> | null | undefined): SubagentsConfig {
  return {
    enabled: raw?.enabled !== false,
    max_depth: Math.max(1, Math.min(Number(raw?.max_depth || 1), 3)),
    subagents: Array.isArray(raw?.subagents)
      ? raw!.subagents
          .filter((item) => item && typeof item === 'object')
          .map((item) => ({
            id: String(item.id || ''),
            name: String(item.name || ''),
            description: String(item.description || ''),
            enabled: item.enabled !== false,
            model_id: String(item.model_id || ''),
            system_prompt: String(item.system_prompt || ''),
            allowed_tools: Array.isArray(item.allowed_tools)
              ? item.allowed_tools.map((v) => String(v))
              : [],
            denied_tools: Array.isArray(item.denied_tools)
              ? item.denied_tools.map((v) => String(v))
              : [],
            max_steps: Number(item.max_steps || 4) || 4,
            tool_result_max_chars:
              item.tool_result_max_chars === undefined || item.tool_result_max_chars === null
                ? -1
                : Number(item.tool_result_max_chars),
            thinking_level: String(item.thinking_level || 'inherit'),
          }))
      : [],
  }
}

async function loadSubagentSessions() {
  try {
    const rows = await apiGet<SubagentSession[]>('/sessions')
    subagentSessions.value = (rows || [])
      .filter((item) => item.platform === 'subagent')
      .sort((a, b) => Number(b.updated_at || 0) - Number(a.updated_at || 0))
      .slice(0, 20)
  } catch {
    subagentSessions.value = []
  }
}

function scheduleSessionsRefresh(delay = 250) {
  if (sessionRefreshTimer) window.clearTimeout(sessionRefreshTimer)
  sessionRefreshTimer = window.setTimeout(() => {
    sessionRefreshTimer = undefined
    void loadSubagentSessions()
  }, delay)
}

function connectSse() {
  eventSource = new EventSource('/api/v1/stream/events')
  eventSource.onmessage = (msg) => {
    try {
      const payload = JSON.parse(msg.data)
      const data = payload.data || {}
      if (payload.topic === 'session_stream' && (data.subagent_id || data.subagent_name)) {
        const sid = String(data.session_id || '')
        if (sid) {
          const type = String(data.type || '')
          const next = { ...runningSessionIds.value }
          if (type === 'start') next[sid] = true
          else if (type === 'finished' || type === 'error') delete next[sid]
          runningSessionIds.value = next
          scheduleSessionsRefresh(type === 'start' ? 100 : 400)
        }
      }
    } catch {
      // ignore malformed heartbeats
    }
  }
}

function openSubagentSession(sessionId: string) {
  void router.push({ path: '/sessions', query: { session: sessionId } })
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [configRes, providerRes, toolRes] = await Promise.all([
      apiGet<{ values: SubagentsConfig }>('/config/subagents'),
      apiGet<{
        models?: Array<{ id: string; model?: string; enable?: boolean; model_type?: string }>
      }>('/providers').catch(() => ({ models: [] })),
      apiGet<{ tools?: Array<{ name: string }> }>('/tools').catch(() => ({ tools: [] })),
    ])
    configValues.value = normalizeConfig(configRes.values)
    modelOptions.value = (providerRes.models || [])
      .filter((model) => model.enable !== false && (!model.model_type || model.model_type === 'chat'))
      .map((model) => ({
        title: model.id,
        value: model.id,
        subtitle: model.model || '',
      }))
    toolNames.value = (toolRes.tools || []).map((tool) => String(tool.name || '')).filter(Boolean)
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function persist(next: SubagentsConfig, message = '') {
  saving.value = true
  error.value = ''
  try {
    const res = await apiPut<{ values: SubagentsConfig }>('/config/subagents', next)
    configValues.value = normalizeConfig(res.values || next)
    if (message) ui.notify(message)
    return true
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
    ui.notify(error.value, 'error')
    return false
  } finally {
    saving.value = false
  }
}

async function setEnabled(value: boolean | null) {
  savingSettings.value = true
  try {
    const next = { ...configValues.value, enabled: Boolean(value) }
    await persist(next, next.enabled ? '已启用子代理' : '已关闭子代理')
  } finally {
    savingSettings.value = false
  }
}

async function setMaxDepth(value: string | number | null) {
  const depth = Math.max(1, Math.min(Number(value || 1), 3))
  const next = { ...configValues.value, max_depth: depth }
  await persist(next, '已更新最大委派深度')
}

function openCreate() {
  editingId.value = ''
  Object.assign(form, {
    id: '',
    name: '',
    description: '',
    enabled: true,
    model_id: '',
    system_prompt: '',
    allowed_tools: [],
    denied_tools: [],
    max_steps: 4,
    tool_result_max_chars: -1,
    thinking_level: 'inherit',
  })
  formError.value = ''
  dialog.value = true
}

function openEdit(item: SubagentItem) {
  editingId.value = item.id
  Object.assign(form, {
    id: item.id,
    name: item.name || '',
    description: item.description || '',
    enabled: item.enabled !== false,
    model_id: item.model_id || '',
    system_prompt: item.system_prompt || '',
    allowed_tools: [...(item.allowed_tools || [])],
    denied_tools: [...(item.denied_tools || [])],
    max_steps: Number(item.max_steps || 4),
    tool_result_max_chars:
      item.tool_result_max_chars === undefined || item.tool_result_max_chars === null
        ? -1
        : Number(item.tool_result_max_chars),
    thinking_level: item.thinking_level || 'inherit',
  })
  formError.value = ''
  dialog.value = true
}

function cleanList(values: unknown): string[] {
  if (!Array.isArray(values)) return []
  return values.map((item) => String(item || '').trim()).filter(Boolean)
}

async function saveSubagent() {
  formError.value = ''
  const id = String(form.id || '').trim()
  if (!id) {
    formError.value = '请填写子代理 ID'
    return
  }
  if (!/^[A-Za-z0-9_.-]+$/.test(id)) {
    formError.value = '子代理 ID 只能包含字母、数字、下划线、点和短横线'
    return
  }
  if (
    (!editingId.value || editingId.value !== id) &&
    subagents.value.some((item) => item.id === id)
  ) {
    formError.value = `子代理 ID 已存在：${id}`
    return
  }
  const payload: SubagentItem = {
    id,
    name: String(form.name || '').trim(),
    description: String(form.description || '').trim(),
    enabled: Boolean(form.enabled),
    model_id: String(form.model_id || '').trim(),
    system_prompt: String(form.system_prompt || ''),
    allowed_tools: cleanList(form.allowed_tools),
    denied_tools: cleanList(form.denied_tools),
    max_steps: Math.max(1, Math.min(Number(form.max_steps || 4), 16)),
    tool_result_max_chars: Number.isFinite(Number(form.tool_result_max_chars))
      ? Math.trunc(Number(form.tool_result_max_chars))
      : -1,
    thinking_level: form.thinking_level || 'inherit',
  }
  const next = {
    ...configValues.value,
    subagents: [...subagents.value],
  }
  const idx = next.subagents.findIndex((item) => item.id === editingId.value)
  if (idx >= 0) next.subagents[idx] = payload
  else next.subagents.push(payload)
  if (await persist(next, editingId.value ? '子代理已保存' : '子代理已创建')) {
    dialog.value = false
  }
}

async function toggleSubagent(item: SubagentItem) {
  const next = {
    ...configValues.value,
    subagents: subagents.value.map((row) =>
      row.id === item.id ? { ...row, enabled: row.enabled === false } : row,
    ),
  }
  await persist(next, item.enabled === false ? '子代理已启用' : '子代理已禁用')
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  const next = {
    ...configValues.value,
    subagents: subagents.value.filter((item) => item.id !== deleteTarget.value?.id),
  }
  if (await persist(next, '子代理已删除')) deleteTarget.value = null
}

onMounted(() => {
  void load()
  void loadSubagentSessions()
  connectSse()
})

onUnmounted(() => {
  if (sessionRefreshTimer) window.clearTimeout(sessionRefreshTimer)
  eventSource?.close()
})
</script>

<style scoped>
.subagents-settings-card {
  overflow: hidden;
}
.depth-input {
  flex: 0 0 160px;
  width: 160px;
}
.subagent-sessions-head {
  margin-top: 22px;
}
.session-umo {
  max-width: 360px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 900px) {
  .depth-input {
    flex: 1 1 auto;
    width: 100%;
  }
}
</style>
