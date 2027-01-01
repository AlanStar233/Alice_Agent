<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">模型与供应商</h2>
        <div class="page-subtitle">
          创建供应商 → 拉取模型列表 → 导入模型 → 逐个测试连通性
        </div>
      </div>
      <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="loadAll">刷新</v-btn>
    </div>

    <!-- 供应商 -->
    <v-card class="section-card pa-5">
      <div class="d-flex justify-space-between align-center mb-3">
        <div>
          <h3 class="text-h6 m-0">供应商</h3>
          <div class="field-hint">一个供应商对应一个 API 网关/账号，可派生多个模型</div>
        </div>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreateSource">新增供应商</v-btn>
      </div>
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>ID</th>
            <th>类型</th>
            <th>API Base</th>
            <th>密钥</th>
            <th>状态</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="source in sources" :key="source.id">
            <td class="mono">{{ source.id }}</td>
            <td>{{ source.type }}</td>
            <td class="mono text-caption">{{ source.api_base || '-' }}</td>
            <td>
              <v-chip size="small" :color="source.api_key ? 'success' : 'default'" variant="tonal">
                {{ source.api_key ? '已设置' : '未设置' }}
              </v-chip>
            </td>
            <td>
              <v-chip size="small" :color="source.enable !== false ? 'success' : 'default'" variant="tonal">
                {{ source.enable !== false ? '启用' : '禁用' }}
              </v-chip>
            </td>
            <td class="text-right">
              <div class="table-actions">
                <v-btn
                  size="small"
                  variant="tonal"
                  prepend-icon="mdi-pencil-outline"
                  @click="editSource(source)"
                >
                  编辑
                </v-btn>
                <v-btn
                  size="small"
                  variant="tonal"
                  color="primary"
                  prepend-icon="mdi-cloud-download-outline"
                  :loading="loadingModels && selectedSourceId === source.id"
                  @click="fetchModels(source.id)"
                >
                  获取模型
                </v-btn>
                <v-btn
                  size="small"
                  variant="tonal"
                  color="error"
                  prepend-icon="mdi-delete-outline"
                  @click="askDeleteSource(source.id)"
                >
                  删除
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!sources.length">
            <td colspan="6" class="text-center muted py-6">还没有供应商，点击右上角新增</td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <!-- 模型导入 -->
    <v-card class="section-card pa-5">
      <div class="d-flex justify-space-between align-center mb-3">
        <div>
          <h3 class="text-h6 m-0">导入模型</h3>
          <div class="field-hint">先从供应商拉取可用模型，再勾选导入；默认通过接口自动判断模型类型，也可在导入时手动指定（也可手动输入模型名）。Rerank 模型用于知识库检索重排；图像生成模型可在 Web 对话中直接生成图片，也可由 Agent 通过 generate_image 工具调用。</div>
        </div>
      </div>

      <div class="d-flex flex-wrap ga-3 align-center mb-3">
        <v-select
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          v-model="selectedSourceId"
          :items="sourceOptions"
          label="选择供应商"
          hide-details
          style="max-width: 320px"
          @update:model-value="availableModels = []"
        />
        <v-btn
          color="primary"
          variant="tonal"
          prepend-icon="mdi-cloud-download-outline"
          :loading="loadingModels"
          :disabled="!selectedSourceId"
          @click="fetchModels()"
        >
          获取模型列表
        </v-btn>
        <v-text-field
          v-model="modelSearch"
          label="搜索模型"
          prepend-inner-icon="mdi-magnify"
          hide-details
          clearable
          style="max-width: 260px"
        />
      </div>

      <v-alert v-if="modelsError" type="error" variant="tonal" density="compact" class="mb-3">
        {{ modelsError }}
      </v-alert>

      <template v-if="availableModels.length">
        <div class="d-flex ga-2 align-center mb-2">
          <v-btn size="small" variant="text" @click="selectAllAvailable">全选</v-btn>
          <v-btn size="small" variant="text" @click="selectedAvailable = []">清空</v-btn>
          <span class="text-caption muted">
            共 {{ availableModels.length }} 个，已选 {{ selectedAvailable.length }} 个
          </span>
          <v-spacer />
          <v-btn
            color="primary"
            :loading="importing"
            :disabled="!selectedAvailable.length"
            @click="importSelected"
          >
            导入所选模型（{{ selectedAvailable.length }}）
          </v-btn>
        </div>
        <div class="available-models-grid mb-3">
          <v-card
            v-for="model in filteredAvailableModels"
            :key="model"
            variant="outlined"
            class="available-model-card"
            :class="{ selected: selectedAvailable.includes(model) }"
            @click="toggleAvailable(model)"
          >
            <v-checkbox-btn :model-value="selectedAvailable.includes(model)" density="compact" />
            <span class="mono text-body-2 available-model-name">{{ model }}</span>
            <v-chip
              v-if="configuredModelIds.has(`${selectedSourceId}/${model}`)"
              size="x-small"
              color="success"
              variant="tonal"
            >
              已导入
            </v-chip>
          </v-card>
        </div>
      </template>

      <div class="d-flex ga-2 align-center flex-wrap">
        <v-select
          v-model="importModelType"
          :items="modelTypeOptions"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          label="导入模型类型（默认接口探测）"
          hide-details
          style="max-width: 220px"
        />
        <v-text-field
          v-model="manualModelName"
          label="手动添加模型名（如 qwen3.8-max）"
          hide-details
          clearable
          style="max-width: 360px"
          @keyup.enter="addManualModel"
        />
        <v-btn
          variant="tonal"
          prepend-icon="mdi-plus"
          :disabled="!selectedSourceId || !manualModelName.trim()"
          @click="addManualModel"
        >
          添加模型到该源
        </v-btn>
      </div>
    </v-card>

    <!-- 模型调用顺序 -->
    <v-card class="section-card pa-5 mb-4">
      <div class="d-flex justify-space-between align-center mb-2 flex-wrap gap-2">
        <div>
          <h3 class="text-h6 m-0">模型调用顺序</h3>
          <div class="field-hint">
            同类型模型按列表从上到下依次尝试；第一位是首选/默认模型，拖动调整顺序立即生效
          </div>
        </div>
        <div class="order-type-tabs">
          <v-btn
            v-for="opt in orderTypeOptions"
            :key="opt.value"
            size="small"
            :variant="orderModelType === opt.value ? 'flat' : 'tonal'"
            :color="orderModelType === opt.value ? 'primary' : undefined"
            @click="orderModelType = opt.value"
          >
            {{ opt.label }}
            <span class="order-type-count">{{ opt.count }}</span>
          </v-btn>
        </div>
      </div>
      <div v-if="!orderedModels.length" class="fallback-empty">
        当前没有 {{ orderTypeLabel }} 类型的模型
      </div>
      <div v-else class="fallback-list">
        <div
          v-for="(model, idx) in orderedModels"
          :key="model.id"
          class="fallback-row"
          :class="{ 'is-dragging': draggingOrderIndex === idx, 'is-drag-over': dragOverOrderIndex === idx }"
          draggable="true"
          @dragstart="onOrderDragStart(idx, $event)"
          @dragover.prevent="onOrderDragOver(idx, $event)"
          @drop.prevent="onOrderDrop(idx)"
          @dragend="onOrderDragEnd"
        >
          <v-icon size="18" class="fallback-drag-handle" title="拖动调整顺序">mdi-drag-vertical</v-icon>
          <span class="fallback-order">{{ idx + 1 }}</span>
          <div class="fallback-info">
            <div class="fallback-id mono">{{ model.id }}</div>
            <div class="fallback-meta">
              {{ model.model }} · 来源 {{ model.provider_source_id }} ·
              {{ idx === 0 ? '首选模型' : `备选 ${idx}` }}
            </div>
          </div>
          <v-btn
            size="x-small"
            variant="text"
            icon
            title="上移"
            :disabled="idx === 0"
            @click="moveModelOrder(idx, -1)"
          >
            <v-icon size="15">mdi-arrow-up</v-icon>
          </v-btn>
          <v-btn
            size="x-small"
            variant="text"
            icon
            title="下移"
            :disabled="idx === orderedModels.length - 1"
            @click="moveModelOrder(idx, 1)"
          >
            <v-icon size="15">mdi-arrow-down</v-icon>
          </v-btn>
        </div>
      </div>
    </v-card>

    <!-- 已配置模型 -->
    <v-card class="section-card pa-5">
      <div class="d-flex justify-space-between align-center mb-3">
        <div>
          <h3 class="text-h6 m-0">模型列表与连通性测试</h3>
          <div class="field-hint">测试会发送一次真实请求（REPLY `PONG` ONLY），用于检查模型连通性</div>
        </div>
        <v-btn variant="tonal" prepend-icon="mdi-access-point-check" :loading="testingAll" @click="testAll">
          测试全部
        </v-btn>
      </div>
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>模型 ID</th>
            <th>源</th>
            <th>模型名</th>
            <th>类型</th>
            <th>上下文</th>
            <th>Reasoning</th>
            <th>测试结果</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="model in models" :key="model.id">
            <td class="mono">
              {{ model.id }}
              <v-chip v-if="model.id === defaultModel" size="x-small" color="primary" variant="tonal" class="ml-1">
                默认
              </v-chip>
            </td>
            <td class="mono text-caption">{{ model.provider_source_id }}</td>
            <td class="mono text-caption">{{ model.model }}</td>
            <td>
              <v-select
                :model-value="model.model_type || 'chat'"
                :items="modelTypeEditOptions"
                :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
                density="compact"
                variant="outlined"
                hide-details
                style="width: 112px"
                @update:model-value="(value) => changeModelType(model, String(value))"
              />
            </td>
            <td>{{ model.max_context_tokens || '-' }}</td>
            <td>{{ model.reasoning ? '是' : '否' }}</td>
            <td>
              <template v-if="testResults[model.id]">
                <v-chip
                  size="small"
                  :color="testStatusColor(testResults[model.id].status)"
                  variant="tonal"
                >
                  <v-icon
                    size="12"
                    start
                  >
                    {{
                      testResults[model.id].status === 'available'
                        ? 'mdi-check-circle-outline'
                        : 'mdi-alert-circle-outline'
                    }}
                  </v-icon>
                  {{ testStatusLabel(testResults[model.id].status) }}
                </v-chip>
                <span v-if="testResults[model.id].latency_ms" class="text-caption muted ml-1">
                  {{ Math.round(testResults[model.id].latency_ms || 0) }} ms
                </span>
                <div v-if="testResults[model.id].error" class="text-error text-caption test-error">
                  {{ testResults[model.id].error }}
                </div>
              </template>
              <span v-else class="muted text-caption">未测试</span>
            </td>
            <td class="text-right">
              <div class="table-actions">
                <v-btn
                  size="small"
                  variant="tonal"
                  color="primary"
                  prepend-icon="mdi-access-point-check"
                  :loading="testingIds.includes(model.id)"
                  @click="testModel(model.id)"
                >
                  测试
                </v-btn>
                <v-btn
                  v-if="model.id !== defaultModel && (model.model_type || 'chat') === 'chat'"
                  size="small"
                  variant="tonal"
                  prepend-icon="mdi-star-outline"
                  @click="setDefault(model.id)"
                >
                  设为默认
                </v-btn>
                <v-btn
                  size="small"
                  variant="tonal"
                  prepend-icon="mdi-pencil-outline"
                  @click="openModelEdit(model)"
                >
                  编辑
                </v-btn>
                <v-btn
                  size="small"
                  variant="tonal"
                  color="error"
                  prepend-icon="mdi-delete-outline"
                  @click="askDeleteModel(model.id)"
                >
                  删除
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!models.length">
            <td colspan="8" class="text-center muted py-6">还没有导入模型</td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <!-- 供应商编辑弹窗 -->
    <v-dialog v-model="sourceDialog" max-width="720">
      <v-card class="pa-6">
        <div class="text-h6 mb-4">{{ editingSourceId ? '编辑供应商' : '新增供应商' }}</div>
        <v-alert v-if="sourceError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ sourceError }}
        </v-alert>
        <v-select
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          v-if="!editingSourceId"
          v-model="selectedTemplate"
          :items="templateOptions"
          label="快速模板（可选，选择后自动填充 id / api_base）"
          class="mb-3"
          @update:model-value="applyTemplate"
        />
        <div v-if="sourceFields.length" class="config-form">
          <SchemaForm
            v-model="sourceForm"
            :fields="sourceFields"
            :errors="sourceFieldErrors"
          />
        </div>
        <div class="d-flex ga-2 justify-end mt-4">
          <v-btn variant="text" @click="sourceDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="savingSource" @click="saveSource">保存供应商</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <!-- 模型编辑弹窗 -->
    <v-dialog v-model="modelDialog" max-width="680">
      <v-card class="pa-6">
        <div class="text-h6 mb-1">编辑模型</div>
        <div class="text-caption muted mono mb-4">{{ editingModelId }}</div>
        <v-alert v-if="modelFormError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ modelFormError }}
        </v-alert>
        <div v-if="modelEditFields.length" class="config-form">
          <SchemaForm v-model="modelForm" :fields="modelEditFields" :errors="[]" />
        </div>
        <div class="d-flex justify-end ga-2 mt-4">
          <v-btn variant="text" @click="modelDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="savingModel" @click="saveModelEdit">保存模型</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <ConfirmDialog
      v-model="deleteDialog"
      title="确认删除"
      :message="deleteMessage"
      :detail="deleteTarget?.id"
      :loading="deleting"
      @confirm="confirmDelete"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiDelete, apiGet, apiPost, apiPut, ApiError } from '@/api/client'
import ConfirmDialog from '@/components/common/ConfirmDialog.vue'
import SchemaForm from '@/components/schema-form/SchemaForm.vue'
import type { FieldSchema } from '@/stores/meta'
import { useMetaStore } from '@/stores/meta'
import { useUiStore } from '@/stores/ui'
import { cloneDeep } from '@/utils/schema'
import {
  modelTypeLabel,
  testStatusColor,
  testStatusLabel,
} from '@/utils/status'

interface ProviderSource {
  id: string
  type: string
  api_base?: string
  api_key?: string
  enable?: boolean
  headers?: Record<string, any>
  stream_options?: boolean
  timeout?: number
}

interface ModelConfig {
  id: string
  provider_source_id: string
  model: string
  model_type?: string
  enable?: boolean
  max_context_tokens?: number
  reasoning?: boolean
}

interface TestResult {
  status: 'available' | 'unavailable'
  error?: string | null
  latency_ms?: number | null
}

const meta = useMetaStore()
const ui = useUiStore()

const loading = ref(false)
const savingSource = ref(false)
const sourceDialog = ref(false)
const sourceError = ref('')
const sourceFieldErrors = ref<Array<{ field: string; message: string }>>([])
const sources = ref<ProviderSource[]>([])
const models = ref<ModelConfig[]>([])
const defaultModel = ref('')
const orderModelType = ref<'chat' | 'asr' | 'embedding' | 'rerank' | 'image'>('chat')
const draggingOrderIndex = ref<number | null>(null)
const dragOverOrderIndex = ref<number | null>(null)
const importModelType = ref('auto')
const modelTypeOptions = [
  { title: '接口探测（推荐）', value: 'auto' },
  { title: 'Chat 对话', value: 'chat' },
  { title: 'ASR 语音识别', value: 'asr' },
  { title: 'Embedding 向量', value: 'embedding' },
  { title: 'Rerank 重排', value: 'rerank' },
  { title: '图像生成 Image', value: 'image' },
]
const modelTypeEditOptions = [
  { title: '对话', value: 'chat' },
  { title: '语音识别', value: 'asr' },
  { title: '向量', value: 'embedding' },
  { title: '重排', value: 'rerank' },
  { title: '图像生成', value: 'image' },
]
const templates = ref<Array<{ id: string; name: string; type: string; api_base: string; description?: string }>>([])
const selectedTemplate = ref('')
const editingSourceId = ref('')
const sourceForm = ref<Record<string, any>>({})
const modelDialog = ref(false)
const editingModelId = ref('')
const modelForm = ref<Record<string, any>>({})
const modelFormError = ref('')
const savingModel = ref(false)

const selectedSourceId = ref('')
const availableModels = ref<string[]>([])
const selectedAvailable = ref<string[]>([])
const modelSearch = ref('')
const manualModelName = ref('')
const loadingModels = ref(false)
const importing = ref(false)
const modelsError = ref('')
const testResults = ref<Record<string, TestResult>>({})
const testingIds = ref<string[]>([])
const testingAll = ref(false)
const deleteDialog = ref(false)
const deleteTarget = ref<{ kind: 'source' | 'model'; id: string } | null>(null)
const deleting = ref(false)
const deleteMessage = computed(() =>
  deleteTarget.value?.kind === 'source'
    ? `确认删除供应商「${deleteTarget.value.id}」及其下所有模型？`
    : `确认删除模型「${deleteTarget.value?.id || ''}」？`,
)

const sourceOptions = computed(() => sources.value.map((s) => ({ title: s.id, value: s.id })))
const templateOptions = computed(() =>
  templates.value.map((t) => ({ title: `${t.name} (${t.id})`, value: t.id, subtitle: t.description })),
)
const sourceFields = computed<FieldSchema[]>(() => {
  const section = meta.schemas.providers
  const sourcesField = section?.fields?.find((f) => f.key === 'sources')
  const fields = sourcesField?.item_fields || []
  return fields.map((field) =>
    field.key === 'type'
      ? {
          ...field,
          options: (field.options || []).filter((opt) => opt.value !== 'mock'),
        }
      : field,
  )
})
const modelEditFields = computed<FieldSchema[]>(() => {
  const section = meta.schemas.providers
  const modelsField = section?.fields?.find((field) => field.key === 'models')
  const fields = modelsField?.item_fields || []
  const managed = new Set(['id', 'provider_source_id', 'model', 'model_type', 'enable'])
  return fields.filter((field) => !managed.has(field.key))
})
const configuredModelIds = computed(() => new Set(models.value.map((m) => m.id)))
const orderTypeOptions = computed(() => {
  const types: Array<{ value: 'chat' | 'asr' | 'embedding' | 'rerank' | 'image'; label: string }> = [
    { value: 'chat', label: 'Chat 对话' },
    { value: 'asr', label: 'ASR 语音识别' },
    { value: 'embedding', label: 'Embedding 向量' },
    { value: 'rerank', label: 'Rerank 重排' },
    { value: 'image', label: '图像生成 Image' },
  ]
  return types.map((item) => ({
    ...item,
    count: models.value.filter((m) => (m.model_type || 'chat') === item.value).length,
  }))
})
const orderTypeLabel = computed(
  () => orderTypeOptions.value.find((item) => item.value === orderModelType.value)?.label || '',
)
const orderedModels = computed(() => {
  const list = models.value.filter((m) => (m.model_type || 'chat') === orderModelType.value)
  if (orderModelType.value === 'chat' && defaultModel.value) {
    const index = list.findIndex((m) => m.id === defaultModel.value)
    if (index > 0) {
      const [primary] = list.splice(index, 1)
      list.unshift(primary)
    }
  }
  return list
})
const filteredAvailableModels = computed(() => {
  const q = (modelSearch.value || '').trim().toLowerCase()
  return availableModels.value.filter((m) => !q || m.toLowerCase().includes(q))
})

function defaultsForSource() {
  const data: Record<string, any> = {}
  for (const field of sourceFields.value) {
    data[field.key] = field.default !== undefined ? cloneDeep(field.default) : field.type === 'bool' ? false : field.type === 'dict' ? {} : field.type === 'int' || field.type === 'float' ? 0 : ''
  }
  return data
}

function fieldDefault(fields: FieldSchema[]) {
  const data: Record<string, any> = {}
  for (const field of fields) {
    data[field.key] = field.default !== undefined ? cloneDeep(field.default) : field.type === 'bool' ? false : field.type === 'dict' ? {} : field.type === 'int' || field.type === 'float' ? 0 : ''
  }
  return data
}

async function loadAll() {
  loading.value = true
  try {
    await meta.ensureLoaded()
    const [sourceRes, providerRes, templateRes] = await Promise.all([
      apiGet<ProviderSource[]>('/provider-sources'),
      apiGet<{ models: ModelConfig[]; default_model: string; fallback_models?: string[] }>(
        '/providers',
      ),
      apiGet<typeof templates.value>('/meta/provider-templates'),
    ])
    sources.value = sourceRes
    models.value = providerRes.models || []
    defaultModel.value = providerRes.default_model || ''
    templates.value = templateRes
    if (!selectedSourceId.value && sources.value.length) {
      selectedSourceId.value = sources.value[0].id
    }
    if (selectedSourceId.value && !sources.value.some((s) => s.id === selectedSourceId.value)) {
      selectedSourceId.value = sources.value[0]?.id || ''
    }
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    loading.value = false
  }
}

function openCreateSource() {
  editingSourceId.value = ''
  selectedTemplate.value = ''
  sourceForm.value = fieldDefault(sourceFields.value)
  sourceError.value = ''
  sourceFieldErrors.value = []
  sourceDialog.value = true
}

function applyTemplate() {
  const template = templates.value.find((t) => t.id === selectedTemplate.value)
  if (!template) return
  sourceForm.value = {
    ...fieldDefault(sourceFields.value),
    ...sourceForm.value,
    type: template.type,
    api_base: template.api_base,
  }
}

function editSource(source: ProviderSource) {
  editingSourceId.value = source.id
  sourceForm.value = { ...fieldDefault(sourceFields.value), ...cloneDeep(source) }
  sourceError.value = ''
  sourceFieldErrors.value = []
  sourceDialog.value = true
}

async function saveSource() {
  savingSource.value = true
  sourceError.value = ''
  sourceFieldErrors.value = []
  try {
    await apiPost('/provider-sources', sourceForm.value)
    sourceDialog.value = false
    ui.notify('供应商已保存')
    await loadAll()
  } catch (err) {
    if (err instanceof ApiError && err.code === 'validation_error' && Array.isArray(err.details)) {
      sourceFieldErrors.value = err.details as Array<{ field: string; message: string }>
      sourceError.value = '配置校验失败'
    } else {
      sourceError.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    savingSource.value = false
  }
}

function askDeleteSource(sourceId: string) {
  deleteTarget.value = { kind: 'source', id: sourceId }
  deleteDialog.value = true
}

async function fetchModels(sourceId?: string) {
  if (sourceId) selectedSourceId.value = sourceId
  if (!selectedSourceId.value) return
  loadingModels.value = true
  modelsError.value = ''
  try {
    const res = await apiGet<{ models: string[] }>(
      `/provider-sources/${encodeURIComponent(selectedSourceId.value)}/models`,
    )
    availableModels.value = res.models || []
    selectedAvailable.value = []
    if (!availableModels.value.length) {
      modelsError.value = '供应商返回的模型列表为空'
    }
  } catch (err) {
    availableModels.value = []
    modelsError.value = err instanceof Error ? err.message : String(err)
  } finally {
    loadingModels.value = false
  }
}

function toggleAvailable(model: string) {
  if (selectedAvailable.value.includes(model)) {
    selectedAvailable.value = selectedAvailable.value.filter((m) => m !== model)
  } else {
    selectedAvailable.value = [...selectedAvailable.value, model]
  }
}

function selectAllAvailable() {
  selectedAvailable.value = filteredAvailableModels.value.slice()
}

async function importModels(names: string[]) {
  if (!selectedSourceId.value || !names.length) return
  importing.value = true
  modelsError.value = ''
  try {
    const res = await apiPost<{
      added: string[]
      skipped: string[]
      failed?: Array<{ model_id: string; error: string }>
      model_types?: Record<string, string>
    }>(
      `/provider-sources/${encodeURIComponent(selectedSourceId.value)}/import-models`,
      {
        models: names,
        model_type: importModelType.value,
      },
    )
    const detected = Object.values(res.model_types || {})
    const detectedEmbedding = detected.filter((value) => value === 'embedding').length
    const detectedAsr = detected.filter((value) => value === 'asr').length
    const detectedRerank = detected.filter((value) => value === 'rerank').length
    const detectedImage = detected.filter((value) => value === 'image').length
    const detectionNote = [
      detectedEmbedding ? `Embedding ${detectedEmbedding} 个` : '',
      detectedAsr ? `ASR ${detectedAsr} 个` : '',
      detectedRerank ? `Rerank ${detectedRerank} 个` : '',
      detectedImage ? `图像生成 ${detectedImage} 个` : '',
    ]
      .filter(Boolean)
      .join('，')
    const failedCount = (res as any).failed?.length || 0
    ui.notify(
      `导入完成：新增 ${res.added.length} 个，跳过 ${res.skipped.length} 个${
        failedCount ? `，探测失败 ${failedCount} 个` : ''
      }${detectionNote ? `（类型：${detectionNote}）` : ''}`,
      failedCount ? 'warning' : 'success',
    )
    selectedAvailable.value = []
    await loadAll()
  } catch (err) {
    modelsError.value = err instanceof Error ? err.message : String(err)
  } finally {
    importing.value = false
  }
}

async function importSelected() {
  await importModels(selectedAvailable.value)
}

async function addManualModel() {
  const name = manualModelName.value.trim()
  if (!name) return
  await importModels([name])
  manualModelName.value = ''
}

function encodeModelPath(id: string) {
  return id.split('/').map(encodeURIComponent).join('/')
}

async function testModel(modelId: string, silent = false) {
  if (!testingIds.value.includes(modelId)) testingIds.value = [...testingIds.value, modelId]
  try {
    const res = await apiPost<TestResult>(`/providers/${encodeModelPath(modelId)}/test`)
    testResults.value = { ...testResults.value, [modelId]: res }
    if (!silent) {
      ui.notify(
        res.status === 'available'
          ? `测试通过：${modelId}（${Math.round(res.latency_ms || 0)} ms）`
          : `测试失败：${modelId} - ${res.error || '未知错误'}`,
        res.status === 'available' ? 'success' : 'error',
      )
    }
  } catch (err) {
    testResults.value = {
      ...testResults.value,
      [modelId]: { status: 'unavailable', error: err instanceof Error ? err.message : String(err) },
    }
    if (!silent) ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    testingIds.value = testingIds.value.filter((id) => id !== modelId)
  }
}

async function testAll() {
  testingAll.value = true
  try {
    const list = [...models.value]
    await Promise.all(list.map((model) => testModel(model.id, true)))
    const passed = list.filter(
      (model) => testResults.value[model.id]?.status === 'available',
    ).length
    ui.notify(
      `已完成全部模型测试：成功 ${passed}/${list.length}`,
      passed === list.length ? 'success' : 'warning',
    )
  } finally {
    testingAll.value = false
  }
}

function openModelEdit(model: ModelConfig) {
  editingModelId.value = model.id
  modelForm.value = cloneDeep(model)
  modelFormError.value = ''
  modelDialog.value = true
}

async function saveModelEdit() {
  const model = models.value.find((item) => item.id === editingModelId.value)
  if (!model) return
  savingModel.value = true
  modelFormError.value = ''
  try {
    await apiPost('/providers', { ...model, ...modelForm.value, id: editingModelId.value })
    modelDialog.value = false
    ui.notify('模型配置已保存')
    await loadAll()
  } catch (err) {
    modelFormError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingModel.value = false
  }
}

async function changeModelType(model: ModelConfig, modelType: string) {
  if ((model.model_type || 'chat') === modelType) return
  try {
    await apiPost('/providers', { ...model, model_type: modelType })
    ui.notify(`模型 ${model.id} 类型已更新为 ${modelTypeLabel(modelType)}`)
    await loadAll()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function setDefault(modelId: string) {
  const chatIds = models.value
    .filter((m) => (m.model_type || 'chat') === 'chat')
    .map((m) => m.id)
  const ids = [modelId, ...chatIds.filter((id) => id !== modelId)]
  await saveModelOrder('chat', ids, '默认模型已更新（已移动到调用顺序首位）')
}

function askDeleteModel(modelId: string) {
  deleteTarget.value = { kind: 'model', id: modelId }
  deleteDialog.value = true
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  const { kind, id } = deleteTarget.value
  deleting.value = true
  try {
    if (kind === 'source') {
      await apiDelete(`/provider-sources/${encodeURIComponent(id)}`)
      ui.notify('供应商已删除')
    } else {
      await apiDelete(`/providers/${encodeModelPath(id)}`)
      ui.notify('模型已删除')
    }
    deleteDialog.value = false
    deleteTarget.value = null
    await loadAll()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deleting.value = false
  }
}

async function saveModelOrder(
  modelType: 'chat' | 'asr' | 'embedding' | 'rerank' | 'image',
  modelIds: string[],
  successMessage?: string,
) {
  try {
    const res = await apiPost<{
      models: ModelConfig[]
      default_model: string
      fallback_models?: string[]
    }>('/providers/reorder', { model_type: modelType, model_ids: modelIds })
    models.value = res.models || []
    defaultModel.value = res.default_model || ''
    if (successMessage) ui.notify(successMessage)
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
    await loadAll()
  }
}

async function moveModelOrder(index: number, delta: number) {
  const list = orderedModels.value
  const target = index + delta
  if (target < 0 || target >= list.length) return
  const ids = list.map((m) => m.id)
  const [item] = ids.splice(index, 1)
  ids.splice(target, 0, item)
  await saveModelOrder(orderModelType.value, ids)
}

function onOrderDragStart(index: number, event: DragEvent) {
  draggingOrderIndex.value = index
  dragOverOrderIndex.value = index
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', String(index))
  }
}

function onOrderDragOver(index: number, event: DragEvent) {
  if (draggingOrderIndex.value === null) return
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  dragOverOrderIndex.value = index
}

async function onOrderDrop(index: number) {
  const from = draggingOrderIndex.value
  draggingOrderIndex.value = null
  dragOverOrderIndex.value = null
  if (from === null || from === index) return
  const ids = orderedModels.value.map((m) => m.id)
  const [item] = ids.splice(from, 1)
  ids.splice(index, 0, item)
  await saveModelOrder(orderModelType.value, ids, '模型调用顺序已更新')
}

function onOrderDragEnd() {
  draggingOrderIndex.value = null
  dragOverOrderIndex.value = null
}


onMounted(loadAll)
</script>

<style scoped>
.available-models-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 8px;
  max-height: 280px;
  overflow-y: auto;
}
.available-model-card {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  cursor: pointer;
  border-color: var(--alice-border) !important;
}
.available-model-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.available-model-card.selected {
  border-color: rgb(var(--v-theme-primary)) !important;
  background: rgba(var(--v-theme-primary), 0.08);
}
.test-error {
  max-width: 260px;
  white-space: pre-wrap;
  word-break: break-word;
}
.order-type-tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.order-type-count {
  margin-left: 4px;
  opacity: 0.7;
  font-size: 10.5px;
}
.fallback-empty {
  padding: 12px 14px;
  border: 1px dashed var(--alice-border);
  border-radius: 10px;
  color: var(--alice-subtle);
  font-size: 11.5px;
}
.fallback-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.fallback-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border: 1px solid var(--alice-border);
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.02);
  cursor: grab;
  transition: background-color 0.14s ease, border-color 0.14s ease, opacity 0.14s ease;
}
.fallback-row:hover {
  background: rgba(var(--v-theme-primary), 0.045);
}
.fallback-row.is-dragging {
  opacity: 0.45;
  cursor: grabbing;
}
.fallback-row.is-drag-over {
  border-color: rgba(var(--v-theme-primary), 0.45);
  background: rgba(var(--v-theme-primary), 0.08);
}
.fallback-drag-handle {
  color: var(--alice-subtle);
  cursor: grab;
  flex-shrink: 0;
}
.fallback-order {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 6px;
  background: rgba(var(--v-theme-primary), 0.1);
  color: rgb(var(--v-theme-primary));
  font-size: 10.5px;
  font-weight: 700;
  flex-shrink: 0;
}
.fallback-info {
  flex: 1;
  min-width: 0;
}
.fallback-id {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fallback-meta {
  color: var(--alice-subtle);
  font-size: 10.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
