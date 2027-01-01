<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">知识库</h2>
        <div class="page-subtitle">
          内置 RAG（SQLite 混合检索 + 供应商 Embedding + Rerank 重排）与外部知识库（WeKnora / Dify / RAGFlow / AnythingLLM / 通用 OpenAPI）
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="loadAll">
          刷新
        </v-btn>
        <v-btn
          v-if="activeTab === 'builtin'"
          color="primary"
          prepend-icon="mdi-plus"
          @click="openCreateKb"
        >
          新建内置知识库
        </v-btn>
        <v-btn
          v-else-if="activeTab === 'external'"
          color="primary"
          prepend-icon="mdi-plus"
          @click="openCreateExternal"
        >
          新增外部知识库
        </v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>
    <v-alert
      v-if="!embeddingModels.length"
      type="warning"
      variant="tonal"
      density="compact"
      class="mb-4"
    >
      尚未检测到可用的 Embedding 模型。请先到「模型与供应商」添加并启用 Embedding 类型模型，才能创建内置知识库。
    </v-alert>

    <v-tabs v-model="activeTab" class="knowledge-tabs mb-4">
      <v-tab value="builtin">
        内置知识库
        <span class="kb-tab-count">{{ kbs.length }}</span>
      </v-tab>
      <v-tab value="external">
        外部知识库
        <span class="kb-tab-count">{{ externalProviders.length }}</span>
      </v-tab>
      <v-tab value="settings">知识库设置</v-tab>
    </v-tabs>

    <template v-if="activeTab === 'builtin'">
      <v-row>
        <v-col v-for="kb in kbs" :key="kb.id" cols="12" md="6" lg="4">
          <v-card class="section-card pa-5 kb-card">
            <div class="d-flex justify-space-between align-start ga-3">
              <div class="d-flex align-center ga-2" style="min-width: 0">
                <div class="kb-icon">
                  <v-icon size="18" color="primary">mdi-book-open-variant</v-icon>
                </div>
                <div style="min-width: 0">
                  <div class="kb-name">{{ kb.name }}</div>
                  <div class="mono text-caption muted">{{ kb.id }}</div>
                </div>
              </div>
              <v-chip
                size="x-small"
                :color="kb.embedding_available ? 'success' : 'warning'"
                variant="tonal"
              >
                {{ kb.embedding_available ? 'Embedding 就绪' : 'Embedding 不可用' }}
              </v-chip>
            </div>
            <div class="kb-desc mt-3">{{ kb.description || '暂无描述' }}</div>
            <div class="kb-meta mt-3">
              <span><v-icon size="13">mdi-file-outline</v-icon>{{ kb.document_count || 0 }} 文档</span>
              <span><v-icon size="13">mdi-view-grid-outline</v-icon>{{ kb.chunk_count || 0 }} 分块</span>
              <span><v-icon size="13">mdi-cube-outline</v-icon>{{ kb.effective_embedding_model || '自动' }}</span>
            </div>
            <div class="d-flex flex-wrap ga-2 mt-4">
              <v-btn
                size="small"
                color="primary"
                variant="tonal"
                prepend-icon="mdi-file-document-outline"
                @click="openKb(kb)"
              >
                上传文档 / 检索
              </v-btn>
              <v-btn size="small" variant="tonal" prepend-icon="mdi-pencil-outline" @click="openEditKb(kb)">
                编辑
              </v-btn>
              <v-spacer />
              <v-btn
                size="small"
                variant="tonal"
                color="error"
                prepend-icon="mdi-delete-outline"
                @click="pendingDelete = { type: 'kb', kb }"
              >
                删除
              </v-btn>
            </div>
          </v-card>
        </v-col>
        <v-col v-if="!kbs.length && !loading" cols="12">
          <v-card class="section-card kb-empty-card">
            <div class="kb-empty-icon">
              <v-icon size="26" color="primary">mdi-book-open-variant</v-icon>
            </div>
            <div class="text-h6 font-weight-semibold mt-3">还没有内置知识库</div>
            <div class="page-subtitle mt-1" style="text-align: center">
              点击右上角「新建内置知识库」，上传文档后 Agent 即可在对话中检索并引用
            </div>
            <v-btn class="mt-4" color="primary" prepend-icon="mdi-plus" @click="openCreateKb">
              新建内置知识库
            </v-btn>
          </v-card>
        </v-col>
      </v-row>
    </template>

    <v-card v-else-if="activeTab === 'external'" class="section-card pa-5">
      <div class="mb-3">
        <h3 class="text-h6 m-0">外部知识库</h3>
        <div class="field-hint">
          配置并测试外部知识源：WeKnora / Dify / RAGFlow / AnythingLLM / 通用 OpenAPI
        </div>
      </div>
      <div v-if="externalProviders.length" class="ext-provider-list">
        <div v-for="provider in externalProviders" :key="provider.id" class="ext-provider-row">
          <div class="d-flex align-center ga-2" style="min-width: 0">
            <v-chip size="x-small" variant="tonal" color="primary">{{ externalTypeLabel(provider.type) }}</v-chip>
            <span class="font-weight-medium">{{ provider.name || provider.id }}</span>
            <span class="mono text-caption muted">{{ provider.id }}</span>
          </div>
          <div class="text-caption muted ext-provider-meta">
            <span class="mono">{{ provider.api_base || '-' }}</span>
            <span>dataset={{ provider.dataset_id || '-' }}</span>
            <v-chip
              size="x-small"
              :color="provider.enabled === false ? 'default' : 'success'"
              variant="tonal"
            >
              {{ provider.enabled === false ? '已禁用' : '启用' }}
            </v-chip>
          </div>
          <div class="table-actions">
            <v-btn
              size="small"
              variant="tonal"
              prepend-icon="mdi-connection"
              :loading="testingExternalId === provider.id"
              @click="testExternal(provider)"
            >
              测试连接
            </v-btn>
            <v-btn
              size="small"
              variant="tonal"
              prepend-icon="mdi-pencil-outline"
              @click="openEditExternal(provider)"
            >
              编辑
            </v-btn>
            <v-btn
              size="small"
              variant="tonal"
              color="error"
              prepend-icon="mdi-delete-outline"
              @click="pendingDelete = { type: 'external', kb: blankKb, provider }"
            >
              删除
            </v-btn>
          </div>
        </div>
      </div>
      <div v-else class="kb-empty-card">
        <div class="kb-empty-icon">
          <v-icon size="26" color="primary">mdi-api</v-icon>
        </div>
        <div class="text-h6 font-weight-semibold mt-3">还没有外部知识库</div>
        <div class="page-subtitle mt-1" style="text-align: center">
          接入 WeKnora、Dify、RAGFlow、AnythingLLM 或通用 OpenAPI 知识库服务
        </div>
        <v-btn class="mt-4" color="primary" prepend-icon="mdi-plus" @click="openCreateExternal">
          新增外部知识库
        </v-btn>
      </div>
      <v-alert
        v-if="externalTestResult"
        :type="externalTestResult.ok ? 'success' : 'error'"
        variant="tonal"
        density="compact"
        class="mt-3"
      >
        <template v-if="externalTestResult.ok">
          连接成功 · {{ externalTestResult.latency_ms }} ms · 返回 {{ externalTestResult.hits }} 条示例结果
        </template>
        <template v-else>连接失败：{{ externalTestResult.error }}</template>
      </v-alert>
    </v-card>

    <template v-else>
      <v-alert type="info" variant="tonal" density="compact" class="mb-3">
        <div class="font-weight-medium mb-1">Rerank 检索重排</div>
        <div class="text-caption">
          开启「启用检索重排（Rerank）」后，混合检索候选会按关键词覆盖、文档去重重新排序；填写「重排模型 ID」可调用模型类型为 Rerank 的供应商模型（POST /rerank）做语义重排，留空使用本地启发式重排。请先在「模型与供应商」添加并启用 Rerank 类型模型。可在下方全局或单个 Agent 中配置，检索测试会显示重排分与原始分。
        </div>
      </v-alert>
      <AgentPolicyConfig
        section-key="knowledge"
        :exclude-fields="['external_providers']"
        :field-suggestions="{
          embedding_model_id: embeddingModelSuggestions,
          rerank_model_id: rerankModelSuggestions,
        }"
        embedded
        hide-header
        scope-hint="可为不同机器人实例配置知识库检索开关、注入预算、Top K、阈值与检索策略"
      />
    </template>

    <!-- Create/edit KB -->
    <v-dialog v-model="kbDialog" max-width="680">
      <v-card class="pa-6">
        <div class="text-h6 mb-4">{{ editingKbId ? '编辑知识库' : '新建内置知识库' }}</div>
        <v-alert v-if="kbFormError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ kbFormError }}
        </v-alert>
        <v-text-field
          v-model="kbForm.name"
          label="知识库名称"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />
        <v-text-field
          v-model="kbForm.description"
          label="描述"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />
        <v-select
          v-model="kbForm.embedding_model_id"
          :items="embeddingModelItems"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          label="Embedding 模型（留空自动使用默认）"
          variant="outlined"
          density="comfortable"
          hide-details
          clearable
          class="mb-3"
        />
        <div class="kb-form-grid">
          <v-text-field v-model.number="kbForm.chunk_size" type="number" label="分块大小（字符）" variant="outlined" density="comfortable" hide-details />
          <v-text-field v-model.number="kbForm.chunk_overlap" type="number" label="分块重叠（字符）" variant="outlined" density="comfortable" hide-details />
          <v-text-field v-model.number="kbForm.top_k" type="number" label="默认返回条数" variant="outlined" density="comfortable" hide-details />
          <v-text-field v-model.number="kbForm.score_threshold" type="number" step="0.01" label="最低分数（0-1）" variant="outlined" density="comfortable" hide-details />
        </div>
        <div class="d-flex justify-end ga-2 mt-4">
          <v-btn variant="text" @click="kbDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="savingKb" @click="saveKb">保存</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <!-- KB detail / docs / search -->
    <v-dialog v-model="detailDialog" max-width="980">
      <v-card class="pa-6 kb-detail-card">
        <div class="d-flex justify-space-between align-start mb-3 gap-3">
          <div style="min-width: 0">
            <div class="text-h6 font-weight-semibold">{{ activeKb?.name }}</div>
            <div class="text-caption muted">{{ activeKb?.description || '暂无描述' }}</div>
          </div>
          <div class="d-flex align-center ga-2">
            <v-btn size="small" variant="tonal" :loading="reindexing" prepend-icon="mdi-refresh" @click="reindexKb">
              重建索引
            </v-btn>
            <v-btn icon variant="text" size="small" @click="detailDialog = false">
              <v-icon>mdi-close</v-icon>
            </v-btn>
          </div>
        </div>
        <v-tabs v-model="detailTab" density="compact" class="mb-3">
          <v-tab value="docs">文档（{{ documents.length }}）</v-tab>
          <v-tab value="search">检索测试</v-tab>
        </v-tabs>

        <div v-if="detailTab === 'docs'" class="kb-detail-body">
          <div class="d-flex align-center ga-2 mb-3 flex-wrap">
            <input ref="docInput" type="file" accept=".txt,.md,.markdown,.json,.csv,.tsv,.yaml,.yml,.xml,.html,.log,.py,.js,.ts,.pdf" class="hidden-file-input" @change="onDocFilePicked" />
            <v-btn color="primary" variant="tonal" prepend-icon="mdi-upload-outline" :loading="uploadingDoc" @click="docInput?.click()">
              上传文本文件
            </v-btn>
            <v-btn variant="tonal" prepend-icon="mdi-text-box-plus-outline" @click="openTextDocDialog">
              粘贴文本
            </v-btn>
            <span class="text-caption muted">支持 txt / md / json / csv / yaml / html / PDF（PDF 自动提取文本，扫描件暂不支持 OCR）</span>
          </div>
          <v-alert v-if="docError" type="error" variant="tonal" density="compact" class="mb-2">{{ docError }}</v-alert>
          <v-table density="comfortable">
            <thead>
              <tr>
                <th>文档</th>
                <th>文件名</th>
                <th>分块</th>
                <th>大小</th>
                <th />
              </tr>
            </thead>
            <tbody>
              <tr v-for="doc in documents" :key="doc.id">
                <td>{{ doc.title }}</td>
                <td class="mono text-caption">{{ doc.filename || '-' }}</td>
                <td>{{ doc.chunk_count }}</td>
                <td class="text-caption">{{ formatBytes(doc.size) }}</td>
                <td class="text-right">
                  <div class="table-actions">
                    <v-btn size="small" variant="tonal" color="error" prepend-icon="mdi-delete-outline" @click="pendingDelete = { type: 'doc', kb: activeKb!, doc }">
                      删除
                    </v-btn>
                  </div>
                </td>
              </tr>
              <tr v-if="!documents.length">
                <td colspan="5" class="text-center muted py-8">还没有文档，上传文件或粘贴文本开始构建知识库</td>
              </tr>
            </tbody>
          </v-table>
        </div>

        <div v-else class="kb-detail-body">
          <div class="d-flex ga-2 align-center mb-3">
            <v-text-field
              v-model="searchQuery"
              placeholder="输入问题或关键词测试检索结果"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              @keyup.enter="searchKb"
            />
            <v-btn color="primary" variant="tonal" :loading="searching" prepend-icon="mdi-magnify" @click="searchKb">
              检索
            </v-btn>
          </div>
          <div class="d-flex justify-space-between align-center gap-2 mb-2 flex-wrap">
            <span class="text-caption muted">检索策略：{{ rerankSummary }}</span>
            <v-chip
              size="x-small"
              :color="rerankEnabled ? 'success' : 'default'"
              variant="tonal"
            >
              Rerank {{ rerankEnabled ? 'ON' : 'OFF' }}
            </v-chip>
          </div>
          <div v-for="(hit, idx) in searchHits" :key="idx" class="kb-hit-card">
            <div class="d-flex justify-space-between align-center gap-2 mb-1">
              <span class="font-weight-medium">
                <span class="text-caption muted mr-1">#{{ idx + 1 }}</span>
                {{ hit.document_title || '文档' }}
              </span>
              <div class="d-flex align-center ga-1 flex-wrap">
                <v-chip
                  v-if="hit.rerank_score !== undefined && hit.rerank_score !== null"
                  size="x-small"
                  color="primary"
                  variant="tonal"
                >
                  重排分 {{ hit.rerank_score }}
                </v-chip>
                <v-chip size="x-small" variant="outlined">
                  {{ hit.rerank_score !== undefined && hit.rerank_score !== null ? '原始分' : 'score' }}
                  {{ hit.score }}
                </v-chip>
              </div>
            </div>
            <div class="text-caption muted mb-2">来源：{{ hit.citation }}</div>
            <div class="kb-hit-content">{{ hit.content }}</div>
          </div>
          <div v-if="searchAttempted && !searchHits.length" class="text-caption muted text-center py-8">
            没有检索到相关片段
          </div>
        </div>
      </v-card>
    </v-dialog>

    <!-- External provider dialog -->
    <v-dialog v-model="externalDialog" max-width="760">
      <v-card class="pa-6 kb-external-dialog-card">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6">{{ editingExternalId ? '编辑外部知识库' : '新增外部知识库' }}</div>
            <div class="text-caption muted">通过真实接口连接外部知识库服务</div>
          </div>
          <v-btn icon variant="text" size="small" @click="externalDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <div class="kb-external-form">
          <v-text-field
            v-model="externalForm.id"
            label="ID"
            placeholder="external-kb"
            variant="outlined"
            density="comfortable"
            hide-details
            :disabled="Boolean(editingExternalId)"
            class="mb-3"
          />
          <div class="config-form">
            <SchemaForm
              v-model="externalForm"
              :fields="externalProviderFields"
              :errors="[]"
            />
          </div>
        </div>
        <div v-if="externalFormError || externalFormTestResult" class="kb-external-feedback mt-3">
          <div v-if="externalFormError" class="kb-feedback-message is-error">
            <v-icon size="17" class="kb-feedback-icon">mdi-alert-circle-outline</v-icon>
            <div class="kb-feedback-text">{{ externalFormError }}</div>
          </div>
          <div
            v-else-if="externalFormTestResult"
            class="kb-feedback-message"
            :class="externalFormTestResult.ok ? 'is-success' : 'is-error'"
          >
            <v-icon size="17" class="kb-feedback-icon">
              {{
                externalFormTestResult.ok
                  ? 'mdi-check-circle-outline'
                  : 'mdi-alert-circle-outline'
              }}
            </v-icon>
            <div class="kb-feedback-text">
              <template v-if="externalFormTestResult.ok">
                连接成功 · {{ externalFormTestResult.latency_ms }} ms · 返回
                {{ externalFormTestResult.hits }} 条示例结果
              </template>
              <template v-else>连接失败：{{ externalFormTestResult.error }}</template>
            </div>
          </div>
        </div>
        <div class="d-flex justify-space-between ga-2 mt-4">
          <v-btn
            variant="tonal"
            prepend-icon="mdi-connection"
            :loading="testingExternalForm"
            @click="testExternalForm"
          >
            测试连接
          </v-btn>
          <div class="d-flex ga-2">
            <v-btn variant="text" @click="externalDialog = false">取消</v-btn>
            <v-btn color="primary" :loading="savingExternal" @click="saveExternal">保存</v-btn>
          </div>
        </div>
      </v-card>
    </v-dialog>

    <!-- Paste text dialog -->
    <v-dialog v-model="textDocDialog" max-width="720">
      <v-card class="pa-6">
        <div class="text-h6 mb-4">粘贴文本入库</div>
        <v-alert v-if="textDocError" type="error" variant="tonal" density="compact" class="mb-3">{{ textDocError }}</v-alert>
        <v-text-field v-model="textDocForm.title" label="文档标题" variant="outlined" density="comfortable" hide-details class="mb-3" />
        <v-text-field v-model="textDocForm.filename" label="文件名（可选）" variant="outlined" density="comfortable" hide-details class="mb-3" />
        <v-textarea v-model="textDocForm.content" label="文档内容" variant="outlined" density="comfortable" rows="10" class="mb-4" />
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="textDocDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="uploadingDoc" @click="createTextDoc">入库</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <!-- Delete confirm -->
    <v-dialog :model-value="Boolean(pendingDelete)" max-width="440">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">
          {{
            pendingDelete?.type === 'kb'
              ? '删除知识库'
              : pendingDelete?.type === 'external'
                ? '删除外部知识库配置'
                : '删除文档'
          }}
        </div>
        <div class="text-body-2 muted mb-4">
          <template v-if="pendingDelete?.type === 'kb'">
            确认删除知识库「{{ pendingDelete.kb.name }}」及其全部文档与索引？
          </template>
          <template v-else-if="pendingDelete?.type === 'external'">
            确认删除外部知识库配置「{{ pendingDelete.provider?.name || pendingDelete.provider?.id }}」？
          </template>
          <template v-else>
            确认删除文档「{{ pendingDelete?.doc?.title }}」及其全部分块？
          </template>
        </div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="pendingDelete = null">取消</v-btn>
          <v-btn color="error" :loading="deleting" @click="confirmDelete">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPatch, apiPost } from '@/api/client'
import AgentPolicyConfig from '@/components/common/AgentPolicyConfig.vue'
import SchemaForm from '@/components/schema-form/SchemaForm.vue'
import type { FieldSchema } from '@/stores/meta'
import { useMetaStore } from '@/stores/meta'
import { useUiStore } from '@/stores/ui'
import { cloneDeep } from '@/utils/schema'
import { formatDateTime } from '@/utils/time'

interface KnowledgeBase {
  id: string
  name: string
  description?: string
  embedding_model_id?: string
  effective_embedding_model?: string
  embedding_available?: boolean
  chunk_size?: number
  chunk_overlap?: number
  top_k?: number
  score_threshold?: number
  document_count?: number
  chunk_count?: number
  created_at?: number
}
interface KbDocument {
  id: string
  kb_id: string
  title: string
  filename?: string
  size?: number
  chunk_count?: number
  created_at?: number
}
interface SearchHit {
  document_title?: string
  rerank_score?: number
  citation?: string
  content: string
  score: number
}
interface ExternalProvider {
  id: string
  name?: string
  type: string
  api_base?: string
  api_key?: string
  auth_type?: string
  dataset_id?: string
  headers?: Record<string, any>
  options?: Record<string, any>
  timeout?: number
  enabled?: boolean
}
interface ModelRow {
  id: string
  model?: string
  provider_source_id?: string
  model_type?: string
  enable?: boolean
}

const ui = useUiStore()
const meta = useMetaStore()
const blankKb = {} as KnowledgeBase
const kbs = ref<KnowledgeBase[]>([])
const embeddingModels = ref<ModelRow[]>([])
const rerankModels = ref<ModelRow[]>([])
const externalProviders = ref<ExternalProvider[]>([])
const loading = ref(true)
const error = ref('')
const activeTab = ref<'builtin' | 'external' | 'settings'>('builtin')

const kbDialog = ref(false)
const savingKb = ref(false)
const editingKbId = ref('')
const kbFormError = ref('')
const kbForm = reactive({
  name: '',
  description: '',
  embedding_model_id: '',
  chunk_size: 500,
  chunk_overlap: 80,
  top_k: 5,
  score_threshold: 0,
})

const detailDialog = ref(false)
const detailTab = ref<'docs' | 'search'>('docs')
const activeKb = ref<KnowledgeBase | null>(null)
const documents = ref<KbDocument[]>([])
const docInput = ref<HTMLInputElement | null>(null)
const uploadingDoc = ref(false)
const docError = ref('')
const reindexing = ref(false)
const searchQuery = ref('')
const searchHits = ref<SearchHit[]>([])
const searching = ref(false)
const searchAttempted = ref(false)
const knowledgeSettings = ref<Record<string, any>>({
  rerank_enabled: true,
  rerank_model_id: '',
  top_k: 5,
  score_threshold: 0,
})
const rerankEnabled = computed(() => knowledgeSettings.value.rerank_enabled !== false)
const rerankSummary = computed(() => {
  const model = String(knowledgeSettings.value.rerank_model_id || '').trim()
  return `${rerankEnabled.value ? 'Rerank 已启用' : 'Rerank 未启用'} · 重排模型：${
    model || '本地启发式'
  } · Top K：${knowledgeSettings.value.top_k ?? 5}`
})

const textDocDialog = ref(false)
const textDocError = ref('')
const textDocForm = reactive({ title: '', filename: '', content: '' })

const testingExternalId = ref('')
const externalTestResult = ref<{ ok: boolean; latency_ms?: number; hits?: number; error?: string } | null>(null)
const pendingDelete = ref<{
  type: 'kb' | 'doc' | 'external'
  kb: KnowledgeBase
  doc?: KbDocument
  provider?: ExternalProvider
} | null>(null)
const deleting = ref(false)
const externalDialog = ref(false)
const editingExternalId = ref('')
const savingExternal = ref(false)
const testingExternalForm = ref(false)
const externalFormError = ref('')
const externalFormTestResult = ref<{ ok: boolean; latency_ms?: number; hits?: number; error?: string } | null>(null)
const externalForm = ref<Record<string, any>>({})

const embeddingModelItems = computed(() =>
  embeddingModels.value.map((model) => ({
    title: `${model.id}（${model.model_type || 'embedding'}）`,
    value: model.id,
  })),
)
const embeddingModelSuggestions = computed(() =>
  embeddingModels.value.map((model) => ({
    title: model.id,
    value: model.id,
    subtitle: model.model_type || 'embedding',
  })),
)
const rerankModelSuggestions = computed(() =>
  rerankModels.value.map((model) => ({
    title: model.id,
    value: model.id,
    subtitle: `Rerank 模型 · ${model.model || model.id}`,
  })),
)
const fallbackExternalProviderFields: FieldSchema[] = [
  { key: 'name', type: 'string', label: '显示名称', default: '' },
  { key: 'type', type: 'select', label: '类型', default: 'weknora', options: [
    { value: 'weknora', label: 'WeKnora' },
    { value: 'dify', label: 'Dify 知识库' },
    { value: 'ragflow', label: 'RAGFlow' },
    { value: 'anythingllm', label: 'AnythingLLM' },
    { value: 'generic_openapi', label: '通用 OpenAPI' },
  ] },
  { key: 'api_base', type: 'string', label: 'API Base', default: '', placeholder: 'http://127.0.0.1:8080' },
  { key: 'api_key', type: 'secret', label: 'API Key / Token', default: '', secret: true },
  { key: 'auth_type', type: 'select', label: '认证方式', default: 'auto', options: [
    { value: 'auto', label: '自动（WeKnora 用 X-API-Key，其余 Bearer）' },
    { value: 'bearer', label: 'Authorization: Bearer' },
    { value: 'x_api_key', label: 'X-API-Key' },
    { value: 'none', label: '不鉴权' },
  ] },
  { key: 'dataset_id', type: 'string', label: '知识库 ID / Dataset ID / Workspace Slug', default: '' },
  { key: 'headers', type: 'dict', label: '额外 Headers', default: {} },
  { key: 'options', type: 'dict', label: '扩展参数', default: {} },
  { key: 'timeout', type: 'int', label: '超时(秒)', default: 30, minimum: 1, maximum: 300 },
  { key: 'enabled', type: 'bool', label: '启用', default: true },
]

const externalProviderFields = computed<FieldSchema[]>(() => {
  const section = meta.schemas.knowledge
  const field = section?.fields?.find((item) => item.key === 'external_providers')
  const fields = (field?.item_fields || []).filter((item) => item.key !== 'id')
  return fields.length ? fields : fallbackExternalProviderFields
})

function externalTypeLabel(type?: string): string {
  return (
    {
      weknora: 'WeKnora',
      dify: 'Dify',
      ragflow: 'RAGFlow',
      anythingllm: 'AnythingLLM',
      generic_openapi: '通用 OpenAPI',
    }[String(type || '')] || String(type || '')
  )
}

function formatBytes(size?: number): string {
  const value = Number(size || 0)
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / 1024 / 1024).toFixed(1)} MB`
}

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    await meta.ensureLoaded()
    const [kbRes, providerRes] = await Promise.all([
      apiGet<KnowledgeBase[]>('/knowledge-bases'),
      apiGet<{ models: ModelRow[] }>('/providers'),
    ])
    kbs.value = kbRes || []
    embeddingModels.value = (providerRes.models || []).filter(
      (model) => (model.model_type || 'chat') === 'embedding' && model.enable !== false,
    )
    rerankModels.value = (providerRes.models || []).filter(
      (model) => model.model_type === 'rerank' && model.enable !== false,
    )
    await Promise.all([loadExternal(), loadKnowledgeSettings()])
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function loadKnowledgeSettings() {
  try {
    const res = await apiGet<{ values?: Record<string, any> }>('/config/knowledge')
    knowledgeSettings.value = { ...knowledgeSettings.value, ...(res.values || {}) }
  } catch {
    // keep defaults
  }
}

async function loadExternal() {
  try {
    externalProviders.value = await apiGet<ExternalProvider[]>('/knowledge/external')
  } catch {
    externalProviders.value = []
  }
}

function openCreateKb() {
  editingKbId.value = ''
  kbForm.name = ''
  kbForm.description = ''
  kbForm.embedding_model_id = ''
  kbForm.chunk_size = 500
  kbForm.chunk_overlap = 80
  kbForm.top_k = 5
  kbForm.score_threshold = 0
  kbFormError.value = ''
  kbDialog.value = true
}

function openEditKb(kb: KnowledgeBase) {
  editingKbId.value = kb.id
  kbForm.name = kb.name
  kbForm.description = kb.description || ''
  kbForm.embedding_model_id = kb.embedding_model_id || ''
  kbForm.chunk_size = kb.chunk_size || 500
  kbForm.chunk_overlap = kb.chunk_overlap || 80
  kbForm.top_k = kb.top_k || 5
  kbForm.score_threshold = kb.score_threshold || 0
  kbFormError.value = ''
  kbDialog.value = true
}

async function saveKb() {
  savingKb.value = true
  kbFormError.value = ''
  const payload = {
    name: kbForm.name,
    description: kbForm.description,
    embedding_model_id: kbForm.embedding_model_id || '',
    chunk_size: Number(kbForm.chunk_size),
    chunk_overlap: Number(kbForm.chunk_overlap),
    top_k: Number(kbForm.top_k),
    score_threshold: Number(kbForm.score_threshold),
  }
  try {
    if (editingKbId.value) {
      await apiPatch(`/knowledge-bases/${encodeURIComponent(editingKbId.value)}`, payload)
      ui.notify('知识库已更新')
      kbDialog.value = false
      await loadAll()
    } else {
      const created = await apiPost<KnowledgeBase>('/knowledge-bases', payload)
      ui.notify('知识库已创建，可以开始上传文档')
      kbDialog.value = false
      await loadAll()
      await openKb(kbs.value.find((item) => item.id === created.id) || created)
    }
  } catch (err) {
    kbFormError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingKb.value = false
  }
}

async function openKb(kb: KnowledgeBase) {
  activeKb.value = kb
  detailTab.value = 'docs'
  docError.value = ''
  searchHits.value = []
  searchQuery.value = ''
  searchAttempted.value = false
  detailDialog.value = true
  await loadDocuments()
}

async function loadDocuments() {
  if (!activeKb.value) return
  try {
    documents.value = await apiGet<KbDocument[]>(
      `/knowledge-bases/${encodeURIComponent(activeKb.value.id)}/documents`,
    )
  } catch (err) {
    docError.value = err instanceof Error ? err.message : String(err)
  }
}

function onDocFilePicked(event: Event) {
  const target = event.target as HTMLInputElement
  const file = target.files?.[0]
  if (!file) return
  const isPdf = file.name.toLowerCase().endsWith('.pdf') || file.type === 'application/pdf'
  const reader = new FileReader()
  if (isPdf) {
    reader.onload = async () => {
      const dataUrl = String(reader.result || '')
      const base64 = dataUrl.includes(',') ? dataUrl.split(',')[1] : ''
      target.value = ''
      await uploadBinaryDocument(file.name, file.name, base64)
    }
    reader.onerror = () => {
      docError.value = '读取 PDF 失败'
      target.value = ''
    }
    reader.readAsDataURL(file)
    return
  }
  reader.onload = async () => {
    const content = String(reader.result || '')
    target.value = ''
    await uploadDocument(file.name, file.name, content)
  }
  reader.onerror = () => {
    docError.value = '读取文件失败'
    target.value = ''
  }
  reader.readAsText(file)
}

async function uploadBinaryDocument(title: string, filename: string, base64: string) {
  if (!activeKb.value) return
  uploadingDoc.value = true
  docError.value = ''
  try {
    await apiPost(`/knowledge-bases/${encodeURIComponent(activeKb.value.id)}/documents`, {
      title,
      filename,
      content_base64: base64,
    })
    ui.notify('文档已入库')
    await Promise.all([loadDocuments(), loadAll()])
  } catch (err) {
    docError.value = err instanceof Error ? err.message : String(err)
  } finally {
    uploadingDoc.value = false
  }
}

async function uploadDocument(title: string, filename: string, content: string) {
  if (!activeKb.value) return
  uploadingDoc.value = true
  docError.value = ''
  try {
    await apiPost(`/knowledge-bases/${encodeURIComponent(activeKb.value.id)}/documents`, {
      title,
      filename,
      content,
    })
    ui.notify('文档已入库')
    await Promise.all([loadDocuments(), loadAll()])
  } catch (err) {
    docError.value = err instanceof Error ? err.message : String(err)
  } finally {
    uploadingDoc.value = false
  }
}

function openTextDocDialog() {
  textDocForm.title = ''
  textDocForm.filename = ''
  textDocForm.content = ''
  textDocError.value = ''
  textDocDialog.value = true
}

async function createTextDoc() {
  if (!textDocForm.content.trim()) {
    textDocError.value = '请输入文档内容'
    return
  }
  uploadingDoc.value = true
  textDocError.value = ''
  try {
    await uploadDocument(
      textDocForm.title.trim() || '粘贴文本',
      textDocForm.filename.trim() || 'pasted.txt',
      textDocForm.content,
    )
    if (!docError.value) textDocDialog.value = false
  } catch (err) {
    textDocError.value = err instanceof Error ? err.message : String(err)
  } finally {
    uploadingDoc.value = false
  }
}

async function searchKb() {
  if (!activeKb.value || !searchQuery.value.trim()) return
  searching.value = true
  searchAttempted.value = true
  try {
    await loadKnowledgeSettings()
    searchHits.value = await apiPost<SearchHit[]>(
      `/knowledge-bases/${encodeURIComponent(activeKb.value.id)}/search`,
      { query: searchQuery.value.trim() },
    )
  } catch (err) {
    docError.value = err instanceof Error ? err.message : String(err)
  } finally {
    searching.value = false
  }
}

async function reindexKb() {
  if (!activeKb.value) return
  reindexing.value = true
  docError.value = ''
  try {
    const res = await apiPost<{ documents: number; chunks: number }>(
      `/knowledge-bases/${encodeURIComponent(activeKb.value.id)}/reindex`,
    )
    ui.notify(`已重建索引：${res.documents} 个文档，${res.chunks} 个分块`)
    await Promise.all([loadDocuments(), loadAll()])
  } catch (err) {
    docError.value = err instanceof Error ? err.message : String(err)
  } finally {
    reindexing.value = false
  }
}

function externalDefaults(): Record<string, any> {
  const data: Record<string, any> = {
    id: '',
    name: '',
    type: 'weknora',
    api_base: '',
    api_key: '',
    auth_type: 'auto',
    dataset_id: '',
    headers: {},
    options: {},
    timeout: 30,
    enabled: true,
  }
  for (const field of externalProviderFields.value) {
    if (field.default !== undefined && data[field.key] === undefined) {
      data[field.key] = cloneDeep(field.default)
    }
  }
  return data
}

function openCreateExternal() {
  editingExternalId.value = ''
  externalForm.value = externalDefaults()
  externalFormError.value = ''
  externalFormTestResult.value = null
  externalDialog.value = true
}

function openEditExternal(provider: ExternalProvider) {
  editingExternalId.value = provider.id
  externalForm.value = { ...externalDefaults(), ...cloneDeep(provider) }
  externalFormError.value = ''
  externalFormTestResult.value = null
  externalDialog.value = true
}

async function testExternalForm() {
  testingExternalForm.value = true
  externalFormError.value = ''
  externalFormTestResult.value = null
  try {
    const res = await apiPost<{ ok: boolean; latency_ms: number; hits: number }>(
      '/knowledge/external/test',
      { provider: externalForm.value },
    )
    externalFormTestResult.value = { ok: true, latency_ms: res.latency_ms, hits: res.hits }
  } catch (err) {
    externalFormTestResult.value = { ok: false, error: err instanceof Error ? err.message : String(err) }
  } finally {
    testingExternalForm.value = false
  }
}

async function saveExternal() {
  if (!String(externalForm.value.id || '').trim()) {
    externalFormError.value = '请填写外部知识库 ID'
    return
  }
  savingExternal.value = true
  externalFormError.value = ''
  try {
    await apiPost('/knowledge/external', externalForm.value)
    externalDialog.value = false
    ui.notify('外部知识库已保存')
    await Promise.all([loadExternal(), loadKnowledgeSettings()])
  } catch (err) {
    externalFormError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingExternal.value = false
  }
}

async function testExternal(provider: ExternalProvider) {
  testingExternalId.value = provider.id
  externalTestResult.value = null
  try {
    const res = await apiPost<{ ok: boolean; latency_ms: number; hits: number }>(
      '/knowledge/external/test',
      { provider_id: provider.id },
    )
    externalTestResult.value = { ok: true, latency_ms: res.latency_ms, hits: res.hits }
  } catch (err) {
    externalTestResult.value = { ok: false, error: err instanceof Error ? err.message : String(err) }
  } finally {
    testingExternalId.value = ''
  }
}

async function confirmDelete() {
  if (!pendingDelete.value) return
  deleting.value = true
  try {
    if (pendingDelete.value.type === 'kb') {
      await apiDelete(`/knowledge-bases/${encodeURIComponent(pendingDelete.value.kb.id)}`)
      ui.notify('知识库已删除')
      if (activeKb.value?.id === pendingDelete.value.kb.id) detailDialog.value = false
    } else if (pendingDelete.value.type === 'external' && pendingDelete.value.provider) {
      await apiDelete(
        `/knowledge/external/${encodeURIComponent(pendingDelete.value.provider.id)}`,
      )
      ui.notify('外部知识库配置已删除')
      await loadExternal()
    } else if (activeKb.value && pendingDelete.value.doc) {
      await apiDelete(
        `/knowledge-bases/${encodeURIComponent(activeKb.value.id)}/documents/${encodeURIComponent(pendingDelete.value.doc.id)}`,
      )
      ui.notify('文档已删除')
      await loadDocuments()
    }
    pendingDelete.value = null
    await loadAll()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deleting.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.knowledge-tabs {
  border-bottom: 1px solid var(--alice-border);
}
.knowledge-tabs .v-tab {
  text-transform: none;
  letter-spacing: 0;
  min-width: 0;
  padding-inline: 16px;
}
.kb-tab-count {
  display: inline-grid;
  place-items: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  margin-left: 6px;
  border-radius: 999px;
  background: rgba(var(--v-theme-primary), 0.12);
  color: rgb(var(--v-theme-primary));
  font-size: 10.5px;
  font-weight: 600;
}
.kb-external-dialog-card {
  max-height: 88vh;
  overflow-y: auto;
}
.kb-external-form {
  overflow: visible;
}
.kb-external-feedback {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.kb-feedback-message {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--alice-border);
  font-size: 12.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
  word-break: break-word;
  white-space: pre-wrap;
}
.kb-feedback-message.is-error {
  color: rgb(var(--v-theme-error));
  background: rgba(var(--v-theme-error), 0.08);
  border-color: rgba(var(--v-theme-error), 0.25);
}
.kb-feedback-message.is-success {
  color: rgb(var(--v-theme-success));
  background: rgba(var(--v-theme-success), 0.08);
  border-color: rgba(var(--v-theme-success), 0.25);
}
.kb-feedback-icon {
  flex: 0 0 auto;
  margin-top: 1px;
}
.kb-feedback-text {
  min-width: 0;
  flex: 1 1 auto;
  max-height: 180px;
  overflow-y: auto;
}
.kb-empty-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 46px 24px;
}
.kb-empty-icon {
  display: grid;
  place-items: center;
  width: 54px;
  height: 54px;
  border-radius: 16px;
  background: var(--alice-soft);
}
.kb-card {
  height: 100%;
  display: flex;
  flex-direction: column;
}
.kb-icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 11px;
  background: var(--alice-soft);
  flex-shrink: 0;
}
.kb-name {
  font-size: 15px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kb-desc {
  font-size: 12px;
  color: var(--alice-muted);
  line-height: 1.6;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 38px;
}
.kb-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 11px;
  color: var(--alice-subtle);
}
.kb-meta span {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.kb-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.kb-detail-card {
  max-height: 88vh;
  overflow-y: auto;
}
.kb-detail-body {
  overflow: visible;
}
.kb-hit-card {
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  margin-bottom: 10px;
  background: rgba(var(--v-theme-on-surface), 0.02);
}
.kb-hit-content {
  font-size: 12.5px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--alice-muted);
}
.ext-provider-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ext-provider-row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px 12px;
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  flex-wrap: wrap;
}
.ext-provider-row > div:first-child {
  flex: 1 1 220px;
}
.ext-provider-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  flex: 1 1 300px;
}
@media (max-width: 720px) {
  .kb-form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
