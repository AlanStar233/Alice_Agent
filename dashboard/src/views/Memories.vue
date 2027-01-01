<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">记忆</h2>
        <div class="page-subtitle">
          短期 / 长期记忆 · 会话 / 全局两级；Agent 智能判断哪些记忆免审批、哪些提交管理员审批
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">新建记忆</v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <div class="section-head-row memory-list-head">
      <div>
        <div class="dashboard-section-title">记忆列表</div>
        <div class="section-subtitle">按短期/长期、全局/会话与状态查看和管理记忆</div>
      </div>
      <span class="text-caption muted">{{ memories.length }} 条记忆</span>
    </div>

    <div class="memory-toolbar-card">
      <div class="memory-filter-row">
        <v-btn
          v-for="item in scopeFilters"
          :key="item.value"
          size="small"
          :variant="scopeFilter === item.value ? 'flat' : 'tonal'"
          :color="scopeFilter === item.value ? 'primary' : undefined"
          @click="scopeFilter = item.value"
        >
          {{ item.label }}
        </v-btn>
        <v-divider vertical class="mx-1" />
        <v-btn
          v-for="item in typeFilters"
          :key="item.value"
          size="small"
          :variant="typeFilter === item.value ? 'flat' : 'tonal'"
          :color="typeFilter === item.value ? 'primary' : undefined"
          @click="typeFilter = item.value"
        >
          {{ item.label }}
        </v-btn>
        <v-divider vertical class="mx-1" />
        <v-btn
          v-for="item in statusFilters"
          :key="item.value"
          size="small"
          :variant="statusFilter === item.value ? 'flat' : 'tonal'"
          :color="statusFilter === item.value ? 'primary' : undefined"
          @click="statusFilter = item.value"
        >
          {{ item.label }}
          <span class="filter-count">{{ statusCounts[item.value] || 0 }}</span>
        </v-btn>
        <v-spacer />
        <v-text-field
          v-model="search"
          placeholder="搜索内容、作用域或 Trace ID"
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          style="max-width: 260px"
        />
      </div>
    </div>

    <v-skeleton-loader v-if="loading && !memories.length" type="card@4" />
    <div v-else-if="!filteredMemories.length" class="memory-empty">
      <v-icon size="40" color="medium-emphasis">mdi-brain</v-icon>
      <div class="font-weight-medium mt-3">暂无记忆</div>
      <div class="text-caption muted mt-1">
        {{ memories.length ? '没有匹配当前筛选条件的记忆' : 'Agent 可以通过 remember_memory 工具，或在上方手动创建' }}
      </div>
    </div>
    <div v-else class="memory-grid">
      <div v-for="memory in filteredMemories" :key="memory.id" class="memory-card">
        <div class="memory-card-head">
          <div class="d-flex align-center ga-2 flex-wrap">
            <v-chip size="x-small" variant="tonal" :color="scopeColor(memory.scope)">
              {{ scopeLabel(memory.scope) }}
            </v-chip>
            <v-chip size="x-small" variant="tonal" :color="typeColor(memory.memory_type)">
              {{ typeLabel(memory.memory_type) }}
            </v-chip>
            <v-chip size="x-small" variant="tonal">{{ categoryLabel(memory.category) }}</v-chip>
            <v-chip size="x-small" variant="tonal" :color="statusColor(memory.status)">
              {{ statusLabel(memory.status) }}
            </v-chip>
            <span class="memory-id mono">#{{ memory.id }}</span>
          </div>
          <div class="memory-actions">
            <v-btn
              v-if="memory.status === 'pending'"
              size="x-small"
              variant="tonal"
              color="success"
              icon="mdi-check"
              title="通过并启用"
              @click="setStatus(memory, 'active')"
            />
            <v-btn
              v-if="memory.status === 'pending'"
              size="x-small"
              variant="tonal"
              color="error"
              icon="mdi-close"
              title="拒绝"
              @click="setStatus(memory, 'rejected')"
            />
            <v-btn
              v-if="memory.status === 'active'"
              size="x-small"
              variant="tonal"
              icon="mdi-archive-outline"
              title="归档"
              @click="setStatus(memory, 'archived')"
            />
            <v-btn
              v-if="memory.status === 'rejected' || memory.status === 'archived'"
              size="x-small"
              variant="tonal"
              color="success"
              icon="mdi-restore"
              title="重新启用"
              @click="setStatus(memory, 'active')"
            />
            <v-btn
              size="x-small"
              variant="text"
              icon="mdi-pencil-outline"
              title="编辑"
              @click="openEdit(memory)"
            />
            <v-btn
              size="x-small"
              variant="text"
              color="error"
              icon="mdi-delete-outline"
              title="删除"
              @click="deleteTarget = memory"
            />
          </div>
        </div>

        <div class="memory-content">{{ memory.content }}</div>

        <div class="memory-card-foot">
          <div class="d-flex align-center justify-space-between ga-2">
            <div class="memory-scope-id" :title="memory.scope_id">
              {{ scopeDisplay(memory) }}
            </div>
            <span v-if="memory.expires_at" class="memory-expiry">
              到期 {{ formatDateTime(memory.expires_at) }}
            </span>
          </div>
          <div class="memory-meta">
            <span>{{ sourceLabel(memory.source) }}</span>
            <span v-if="memory.source_trace_id" class="mono" :title="memory.source_trace_id">
              trace {{ memory.source_trace_id.slice(0, 8) }}…
            </span>
            <span>使用 {{ memory.use_count || 0 }} 次</span>
            <span>{{ formatDateTime(memory.updated_at) }}</span>
          </div>
          <div
            v-if="memory.approval_reason"
            class="memory-approval-reason"
            :title="memory.approval_reason"
          >
            审批：{{ memory.approval_reason }}
          </div>
        </div>
      </div>
    </div>

    <div class="memory-policy-section">
      <AgentScopeSelect
        v-model="policyScope"
        :items="policyScopeOptions"
        :loading="policyLoading"
        hint="选择「全局」设置所有 Agent 的默认记忆策略；选择具体 Agent（机器人实例）可单独覆盖审批策略、短期有效期等配置"
      />
    <ConfigSectionForm
        :key="`memory-policy-${policyScope}`"
        section-key="memory"
        :bot-id="selectedPolicyBotId"
        :endpoint="policyEndpoint"
        @saved="loadPolicyBots"
      />
    </div>

    <v-dialog v-model="dialog" max-width="620">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">{{ editingId ? '编辑记忆' : '新建记忆' }}</div>
            <div class="field-hint">手动维护的记忆由管理员创建，按当前状态直接生效</div>
          </div>
          <v-btn icon variant="text" size="small" @click="dialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>
        <div class="memory-form">
          <div class="memory-form-row">
            <v-select
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              v-model="form.scope"
              :items="scopeOptions"
              item-title="title"
              item-value="value"
              label="记忆级别"
              variant="outlined"
              density="comfortable"
              hide-details
              :disabled="Boolean(editingId)"
              @update:model-value="onFormScopeChange"
            />
            <v-select
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              v-model="form.memory_type"
              :items="typeOptions"
              item-title="title"
              item-value="value"
              label="记忆类型"
              variant="outlined"
              density="comfortable"
              hide-details
            />
          </div>
          <div class="memory-form-row">
            <v-select
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              v-model="form.category"
              :items="categoryOptions"
              item-title="title"
              item-value="value"
              label="类别"
              variant="outlined"
              density="comfortable"
              hide-details
            />
            <v-select
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              v-model="form.status"
              :items="statusOptions"
              item-title="title"
              item-value="value"
              label="状态"
              variant="outlined"
              density="comfortable"
              hide-details
            />
          </div>
          <v-combobox
            v-if="form.scope === 'session'"
            v-model="form.scope_id"
            :items="scopeChoices"
            item-title="title"
            item-value="value"
            :return-object="false"
            label="作用域 ID（会话 UMO）"
            :placeholder="scopePlaceholder"
            variant="outlined"
            density="comfortable"
            :disabled="Boolean(editingId)"
            :hide-no-data="false"
            hint="支持直接搜索或手动输入会话 UMO；下拉项带别名"
            persistent-hint
            class="mb-3"
            @update:model-value="onScopeIdChange"
            :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          >
            <template #item="{ props: itemProps, item }">
              <v-list-item
                v-bind="itemProps"
                :title="item.raw.title"
                :subtitle="item.raw.subtitle"
              />
            </template>
            <template #no-data>
              <v-list-item title="使用输入的自定义作用域 ID" subtitle="无需在下拉列表中存在" />
            </template>
          </v-combobox>
          <div v-else class="text-caption muted mb-3">
            全局记忆作用于所有会话；短期记忆会按系统配置的有效期自动过期。
          </div>
          <v-textarea
            v-model="form.content"
            label="记忆内容"
            rows="4"
            variant="outlined"
            density="comfortable"
            counter="2000"
            maxlength="2000"
            class="mb-3"
          />
        </div>
        <div class="d-flex justify-end ga-2 mt-4">
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn color="primary" :loading="saving" @click="saveMemory">保存</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog :model-value="Boolean(deleteTarget)" max-width="420">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">删除记忆</div>
        <div class="text-body-2 muted mb-4">
          确认删除记忆 #{{ deleteTarget?.id }}？此操作不可恢复。
        </div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="deleteTarget = null">取消</v-btn>
          <v-btn color="error" :loading="saving" @click="removeMemory">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPatch, apiPost } from '@/api/client'
import AgentScopeSelect from '@/components/common/AgentScopeSelect.vue'
import ConfigSectionForm from '@/components/common/ConfigSectionForm.vue'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/time'

interface Memory {
  id: number
  scope: string
  scope_id: string
  memory_type: string
  category: string
  content: string
  source: string
  status: string
  confidence: number
  source_trace_id: string
  approval_reason?: string
  created_at: number
  updated_at: number
  last_used_at: number
  use_count: number
  expires_at?: number | null
}

interface ScopeChoice {
  value: string
  title: string
  subtitle?: string
}

interface BotMemoryPolicy {
  id: string
  name: string
  type: string
  enable?: boolean
  has_override: boolean
}

const GLOBAL_POLICY_SCOPE = '__global__'

const ui = useUiStore()
const memories = ref<Memory[]>([])
const loading = ref(false)
const error = ref('')
const scopeFilter = ref('ALL')
const typeFilter = ref('ALL')
const statusFilter = ref('ALL')
const search = ref('')
const deleteTarget = ref<Memory | null>(null)
const policyBots = ref<BotMemoryPolicy[]>([])
const policyScope = ref(GLOBAL_POLICY_SCOPE)
const policyInitialised = ref(false)
const policyLoading = ref(true)
const selectedPolicyBotId = computed(() =>
  policyScope.value === GLOBAL_POLICY_SCOPE ? undefined : policyScope.value,
)
const policyEndpoint = computed(() =>
  selectedPolicyBotId.value
    ? `/bot-memory-policies/${encodeURIComponent(selectedPolicyBotId.value)}`
    : undefined,
)
const policyScopeOptions = computed(() => [
  {
    title: '全局',
    value: GLOBAL_POLICY_SCOPE,
    subtitle: '未单独配置的 Agent 使用此策略',
  },
  ...policyBots.value.map((bot) => ({
    title: bot.name || bot.id,
    value: bot.id,
    subtitle: `${bot.type} · ${bot.has_override ? '已独立配置' : '继承全局'}`,
  })),
])

const dialog = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const formError = ref('')
const scopeOptionsData = ref<Record<string, ScopeChoice[]>>({
  global: [{ value: 'global', title: '全局', subtitle: '作用于所有会话与消息' }],
  session: [],
})
const form = reactive({
  scope: 'global',
  scope_id: 'global',
  memory_type: 'long_term',
  category: 'preference',
  content: '',
  status: 'active',
})

const scopeFilters = [
  { value: 'ALL', label: '全部级别' },
  { value: 'global', label: '全局' },
  { value: 'session', label: '会话' },
]
const typeFilters = [
  { value: 'ALL', label: '全部类型' },
  { value: 'long_term', label: '长期' },
  { value: 'short_term', label: '短期' },
]
const statusFilters = [
  { value: 'ALL', label: '全部' },
  { value: 'pending', label: '待审批' },
  { value: 'active', label: '已生效' },
  { value: 'archived', label: '已归档' },
  { value: 'rejected', label: '已拒绝' },
]
const scopeOptions = [
  { title: '全局', value: 'global' },
  { title: '会话', value: 'session' },
]
const typeOptions = [
  { title: '长期记忆（持久保留）', value: 'long_term' },
  { title: '短期记忆（按有效期自动过期）', value: 'short_term' },
]
const categoryOptions = [
  { title: '偏好 preference', value: 'preference' },
  { title: '规则 rule', value: 'rule' },
  { title: '事实 fact', value: 'fact' },
  { title: '流程 workflow', value: 'workflow' },
  { title: '纠正 correction', value: 'correction' },
]
const statusOptions = [
  { title: '待审批 pending', value: 'pending' },
  { title: '已生效 active', value: 'active' },
  { title: '已归档 archived', value: 'archived' },
  { title: '已拒绝 rejected', value: 'rejected' },
]

const scopeChoices = computed(() => scopeOptionsData.value.session || [])
const scopePlaceholder = 'wecom_ai_bot:bot-1:group:<chat_id>'

const baseFiltered = computed(() => {
  const q = search.value.trim().toLowerCase()
  return memories.value.filter((m) => {
    if (scopeFilter.value !== 'ALL' && m.scope !== scopeFilter.value) return false
    if (typeFilter.value !== 'ALL' && m.memory_type !== typeFilter.value) return false
    if (q) {
      const text = `${m.content} ${m.scope_id} ${m.category} ${m.source_trace_id} ${m.source} ${
        m.approval_reason || ''
      }`.toLowerCase()
      if (!text.includes(q)) return false
    }
    return true
  })
})

const statusCounts = computed<Record<string, number>>(() => {
  const counts: Record<string, number> = { ALL: baseFiltered.value.length }
  for (const m of baseFiltered.value) {
    counts[m.status] = (counts[m.status] || 0) + 1
  }
  return counts
})

const filteredMemories = computed(() =>
  baseFiltered.value.filter(
    (m) => statusFilter.value === 'ALL' || m.status === statusFilter.value,
  ),
)

function scopeLabel(scope: string) {
  return { global: '全局', session: '会话' }[scope] || scope
}
function scopeColor(scope: string) {
  return { global: 'primary', session: 'info' }[scope] || 'default'
}
function typeLabel(memoryType?: string) {
  return { long_term: '长期', short_term: '短期' }[memoryType || 'long_term'] || memoryType || '长期'
}
function typeColor(memoryType?: string) {
  return (memoryType || 'long_term') === 'short_term' ? 'warning' : 'secondary'
}
function categoryLabel(category: string) {
  return (
    {
      preference: '偏好',
      rule: '规则',
      fact: '事实',
      workflow: '流程',
      correction: '纠正',
    }[category] || category
  )
}
function statusLabel(status: string) {
  return (
    { pending: '待审批', active: '已生效', rejected: '已拒绝', archived: '已归档' }[status] ||
    status
  )
}
function statusColor(status: string) {
  return (
    { pending: 'warning', active: 'success', rejected: 'error', archived: 'default' }[status] ||
    'default'
  )
}
function sourceLabel(source: string) {
  return (
    { manual: '手动创建', agent_tool: 'Agent 自动记录', command: '指令创建', inferred: '自动提炼' }[
      source
    ] || source
  )
}

function scopeDisplay(memory: Memory) {
  if (memory.scope === 'global') return '全局 · 所有会话'
  const found = scopeChoices.value.find((item) => item.value === memory.scope_id)
  return found ? `${found.title} · ${memory.scope_id}` : memory.scope_id
}

async function loadPolicyBots() {
  policyLoading.value = true
  try {
    const res = await apiGet<{ bots?: BotMemoryPolicy[] }>('/bot-memory-policies')
    policyBots.value = res.bots || []
    if (!policyInitialised.value) {
      policyInitialised.value = true
      policyScope.value = GLOBAL_POLICY_SCOPE
    } else if (
      policyScope.value !== GLOBAL_POLICY_SCOPE &&
      !policyBots.value.some((bot) => bot.id === policyScope.value)
    ) {
      policyScope.value = GLOBAL_POLICY_SCOPE
    }
  } catch {
    policyBots.value = []
  } finally {
    policyLoading.value = false
  }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [rows, options] = await Promise.all([
      apiGet<Memory[]>('/memories', { limit: 300 }),
      apiGet<Record<string, ScopeChoice[]>>('/memories/scope-options'),
    ])
    memories.value = rows || []
    scopeOptionsData.value = {
      global: options.global || [{ value: 'global', title: '全局', subtitle: '作用于所有会话与消息' }],
      session: options.session || [],
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function onScopeIdChange(value: unknown) {
  if (typeof value === 'string') form.scope_id = value
}

function onFormScopeChange(scope: string) {
  if (editingId.value) return
  if (scope === 'global') {
    form.scope_id = 'global'
    return
  }
  const choices = scopeChoices.value
  if (!form.scope_id || !choices.some((item) => item.value === form.scope_id)) {
    form.scope_id = choices[0]?.value || ''
  }
}

function openCreate() {
  editingId.value = null
  formError.value = ''
  form.scope = 'global'
  form.scope_id = 'global'
  form.memory_type = 'long_term'
  form.category = 'preference'
  form.content = ''
  form.status = 'active'
  dialog.value = true
}

function openEdit(memory: Memory) {
  editingId.value = memory.id
  formError.value = ''
  form.scope = memory.scope === 'session' ? 'session' : 'global'
  form.scope_id = memory.scope_id
  form.memory_type = memory.memory_type || 'long_term'
  form.category = memory.category
  form.content = memory.content
  form.status = memory.status
  dialog.value = true
}

async function saveMemory() {
  formError.value = ''
  const scopeId = form.scope === 'global' ? 'global' : form.scope_id.trim()
  if (!scopeId) {
    formError.value = '请填写会话作用域 ID'
    return
  }
  if (!form.content.trim()) {
    formError.value = '请填写记忆内容'
    return
  }
  saving.value = true
  try {
    if (editingId.value) {
      await apiPatch(`/memories/${editingId.value}`, {
        content: form.content.trim(),
        category: form.category,
        memory_type: form.memory_type,
        status: form.status,
      })
      ui.notify('记忆已更新')
    } else {
      await apiPost('/memories', {
        scope: form.scope,
        scope_id: scopeId,
        memory_type: form.memory_type,
        category: form.category,
        content: form.content.trim(),
        status: form.status,
        source: 'manual',
      })
      ui.notify('记忆已创建')
    }
    dialog.value = false
    await load()
  } catch (err) {
    formError.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

async function setStatus(memory: Memory, status: string) {
  try {
    await apiPatch(`/memories/${memory.id}`, { status })
    ui.notify(`已${statusLabel(status)}`)
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function removeMemory() {
  if (!deleteTarget.value) return
  saving.value = true
  try {
    await apiDelete(`/memories/${deleteTarget.value.id}`)
    deleteTarget.value = null
    ui.notify('记忆已删除')
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  void loadPolicyBots()
  void load()
})
</script>

<style scoped>
.memory-list-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin: 0 0 10px;
}
.memory-policy-section {
  margin-top: 24px;
}
.memory-toolbar-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 12px 14px;
  margin-bottom: 14px;
}
.memory-filter-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.filter-count {
  margin-left: 4px;
  opacity: 0.7;
  font-size: 10.5px;
}
.memory-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 70px 20px;
  border: 1px dashed var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
}
.memory-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 12px;
}
.memory-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 13px 14px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.memory-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.memory-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}
.memory-id {
  color: var(--alice-subtle);
  font-size: 10px;
}
.memory-content {
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.memory-card-foot {
  border-top: 1px solid var(--alice-border);
  padding-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.memory-scope-id {
  font-size: 10.5px;
  color: rgb(var(--v-theme-primary));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.memory-expiry {
  color: var(--alice-subtle);
  font-size: 10.5px;
  white-space: nowrap;
}
.memory-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.memory-approval-reason {
  color: var(--alice-muted);
  font-size: 10.5px;
  line-height: 1.45;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.memory-form-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 12px;
}
@media (max-width: 720px) {
  .memory-form-row {
    grid-template-columns: 1fr;
  }
}
</style>
