<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">数据管理</h2>
        <div class="page-subtitle">
          数据备份导出、数据包导入恢复，以及缓存条目预览与清理
        </div>
      </div>
      <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="loadAll">
        刷新
      </v-btn>
    </div>

    <v-alert v-if="message" :type="message.type" variant="tonal" density="compact" class="mb-4">
      {{ message.text }}
    </v-alert>

    <div class="data-transfer-grid">
      <!-- Export -->
      <div class="data-card">
        <div class="data-card-head">
          <div class="data-card-icon data-card-icon--export">
            <v-icon size="22">mdi-database-export-outline</v-icon>
          </div>
          <div>
            <div class="data-card-title">导出数据备份</div>
            <div class="data-card-subtitle">选择要包含的数据分类，预览后导出 zip</div>
          </div>
        </div>
        <div class="data-card-body">
          <div class="select-all-row">
            <span class="text-caption muted">选择导出内容</span>
            <v-btn size="x-small" variant="text" @click="toggleAllExport(true)">全选</v-btn>
            <v-btn size="x-small" variant="text" @click="toggleAllExport(false)">全不选</v-btn>
          </div>
          <div class="category-list">
            <div v-for="cat in exportOptions" :key="cat.key" class="category-block">
              <div class="category-row">
                <v-checkbox
                  v-model="selectedExportCategories"
                  :value="cat.key"
                  hide-details
                  density="compact"
                  color="primary"
                />
                <div class="category-info">
                  <div class="category-name">{{ cat.label }}</div>
                  <div class="category-desc">{{ cat.description }}</div>
                </div>
                <div class="category-meta">
                  <span>{{ cat.files }} 个文件</span>
                  <span class="mono">{{ formatBytes(cat.bytes) }}</span>
                </div>
                <v-btn
                  size="x-small"
                  variant="text"
                  icon
                  :title="isExpanded(expandedExport, cat.key) ? '收起' : '展开预览'"
                  @click="toggleExpand(expandedExport, cat.key)"
                >
                  <v-icon size="18">
                    {{ isExpanded(expandedExport, cat.key) ? 'mdi-chevron-up' : 'mdi-chevron-down' }}
                  </v-icon>
                </v-btn>
              </div>
              <div v-if="isExpanded(expandedExport, cat.key)" class="category-items">
                <div v-for="item in cat.items" :key="item.path" class="category-item-row">
                  <span class="mono item-path" :title="item.path">{{ item.path }}</span>
                  <span class="mono muted item-size">{{ formatBytes(item.bytes) }}</span>
                  <v-btn
                    size="x-small"
                    variant="text"
                    prepend-icon="mdi-eye-outline"
                    @click="openExportPreview(item.path)"
                  >
                    预览内容
                  </v-btn>
                </div>
                <div v-if="cat.files > cat.items.length" class="category-items-note">
                  仅展示前 {{ cat.items.length }} 个文件（共 {{ cat.files }} 个），导出时仍会包含该分类全部文件
                </div>
                <div v-if="!cat.items.length" class="category-items-note">
                  该分类当前没有文件
                </div>
              </div>
            </div>
          </div>

        </div>
        <div class="data-card-footer">
          <v-btn
            color="primary"
            prepend-icon="mdi-download-outline"
            :loading="exporting"
            :disabled="!selectedExportCategories.length"
            @click="exportData"
          >
            导出选中的 ZIP
          </v-btn>
        </div>
      </div>

      <!-- Import -->
      <div class="data-card">
        <div class="data-card-head">
          <div class="data-card-icon data-card-icon--import">
            <v-icon size="22">mdi-database-import-outline</v-icon>
          </div>
          <div>
            <div class="data-card-title">导入数据包</div>
            <div class="data-card-subtitle">选择 zip 后先预览内容，再选择要恢复的分类</div>
          </div>
        </div>
        <div class="data-card-body">
          <v-alert type="warning" variant="tonal" density="compact" class="mb-3">
            导入会覆盖所选分类的当前数据；导入前会自动生成一份当前数据备份。
            导入完成后建议重启后端让机器人、MCP 等配置完全生效。
          </v-alert>
          <div class="import-file-row">
            <input
              ref="importInput"
              type="file"
              accept=".zip,application/zip"
              class="hidden-file-input"
              @change="onImportFile"
            />
            <v-btn variant="tonal" prepend-icon="mdi-folder-open-outline" @click="importInput?.click()">
              选择备份 ZIP
            </v-btn>
            <span class="text-caption muted">
              {{ importFile ? `${importFile.name} · ${formatBytes(importFile.size)}` : '未选择文件' }}
            </span>
            <v-btn
              v-if="importFile"
              size="small"
              variant="text"
              :loading="previewingImport"
              @click="previewImportFile"
            >
              重新预览
            </v-btn>
          </div>

          <template v-if="importPreview">
            <div class="import-manifest">
              <span>数据包版本 v{{ importPreview.manifest.version }}</span>
              <span v-if="importPreview.manifest.app_version">
                · Alice_Agent v{{ importPreview.manifest.app_version }}
              </span>
              <span>· {{ importPreview.total_files }} 个文件 · {{ formatBytes(importPreview.total_bytes) }}</span>
              <span v-if="importPreview.manifest.created_at">
                · {{ formatDateTime(importPreview.manifest.created_at) }}
              </span>
            </div>
            <div class="select-all-row">
              <span class="text-caption muted">选择要导入的分类</span>
              <v-btn size="x-small" variant="text" @click="toggleAllImport(true)">全选</v-btn>
              <v-btn size="x-small" variant="text" @click="toggleAllImport(false)">全不选</v-btn>
            </div>
            <div class="category-list category-list--compact">
              <div v-for="cat in importPreview.categories" :key="cat.key" class="category-block">
                <div class="category-row">
                  <v-checkbox
                    v-model="selectedImportCategories"
                    :value="cat.key"
                    hide-details
                    density="compact"
                    color="primary"
                  />
                  <div class="category-info">
                    <div class="category-name">{{ cat.label }}</div>
                    <div class="category-desc">{{ cat.description }}</div>
                  </div>
                  <div class="category-meta">
                    <span>{{ cat.files }} 个</span>
                    <span class="mono">{{ formatBytes(cat.bytes) }}</span>
                  </div>
                  <v-btn
                    size="x-small"
                    variant="text"
                    icon
                    :title="isExpanded(expandedImport, cat.key) ? '收起' : '展开预览'"
                    @click="toggleExpand(expandedImport, cat.key)"
                  >
                    <v-icon size="18">
                      {{ isExpanded(expandedImport, cat.key) ? 'mdi-chevron-up' : 'mdi-chevron-down' }}
                    </v-icon>
                  </v-btn>
                </div>
                <div v-if="isExpanded(expandedImport, cat.key)" class="category-items">
                  <div v-for="item in cat.items" :key="item.path" class="category-item-row">
                    <span class="mono item-path" :title="item.path">{{ item.path }}</span>
                    <span class="mono muted item-size">{{ formatBytes(item.bytes) }}</span>
                    <v-btn
                      size="x-small"
                      variant="text"
                      prepend-icon="mdi-eye-outline"
                      @click="openImportPreview(item.path)"
                    >
                      预览内容
                    </v-btn>
                  </div>
                  <div v-if="cat.files > cat.items.length" class="category-items-note">
                    仅展示前 {{ cat.items.length }} 个文件（共 {{ cat.files }} 个）
                  </div>
                  <div v-if="!cat.items.length" class="category-items-note">
                    该分类当前没有文件
                  </div>
                </div>
              </div>
            </div>
            <v-alert v-if="importResult" type="success" variant="tonal" density="compact" class="mt-3">
              <div>数据导入完成，已替换：{{ importResult.replaced.join('、') || '无' }}</div>
              <div v-if="importResult.backup_path" class="mono import-detail">
                导入前备份：{{ importResult.backup_path }}
              </div>
              <div v-if="importResult.restart_required" class="import-detail">
                请重启后端使机器人、MCP 等运行配置完全生效。
              </div>
            </v-alert>
          </template>
        </div>
        <div class="data-card-footer">
          <v-btn
            color="warning"
            prepend-icon="mdi-upload-outline"
            :disabled="!importFile || !importPreview || !selectedImportCategories.length"
            :loading="importing"
            @click="importData"
          >
            导入选中的分类
          </v-btn>
        </div>
      </div>
    </div>

    <!-- Cache cleanup -->
    <div class="data-card cache-card">
      <div class="d-flex justify-space-between align-start gap-3 mb-2 flex-wrap">
        <div>
          <div class="data-card-title">缓存预览与清理</div>
          <div class="data-card-subtitle">
            可逐条勾选要清理的缓存文件；incoming 入站附件为持久数据，不在此列表
          </div>
        </div>
        <div class="cache-summary">
          <span class="text-caption muted">缓存合计</span>
          <span class="font-weight-semibold">
            {{ cleanupData.total_files }} 个文件 · {{ formatBytes(cleanupData.total_bytes) }}
          </span>
        </div>
      </div>

      <div class="cache-toolbar">
        <div class="cache-filters">
          <v-btn
            size="small"
            :variant="cleanupFilter === 'ALL' ? 'flat' : 'tonal'"
            :color="cleanupFilter === 'ALL' ? 'primary' : undefined"
            @click="cleanupFilter = 'ALL'"
          >
            全部
          </v-btn>
          <v-btn
            v-for="cat in cleanupCategories"
            :key="cat.key"
            size="small"
            :variant="cleanupFilter === cat.key ? 'flat' : 'tonal'"
            :color="cleanupFilter === cat.key ? 'primary' : undefined"
            @click="cleanupFilter = cat.key"
          >
            {{ categoryLabel(cat.key) }}
            <span class="filter-count">{{ cat.files }}</span>
          </v-btn>
        </div>
        <div class="cache-actions">
          <v-btn size="small" variant="text" @click="selectVisibleCleanup(true)">全选当前</v-btn>
          <v-btn size="small" variant="text" @click="selectVisibleCleanup(false)">清空选择</v-btn>
          <v-btn
            size="small"
            color="error"
            variant="tonal"
            prepend-icon="mdi-broom"
            :disabled="!selectedCleanupPaths.length"
            :loading="cleaning"
            @click="cleanupSelected"
          >
            清理选中（{{ selectedCleanupPaths.length }} · {{ formatBytes(selectedCleanupBytes) }}）
          </v-btn>
        </div>
      </div>

      <v-alert v-if="cleanupData.truncated" type="info" variant="tonal" density="compact" class="mb-2">
        缓存文件过多，仅展示了前 {{ cleanupItems.length }} 条；清理选中项后刷新可看到更多。
      </v-alert>
      <v-skeleton-loader v-if="loading && !cleanupItems.length" type="list-item-two-line@4" />
      <div v-else class="cleanup-list">
        <div
          v-for="item in filteredCleanupItems"
          :key="item.path"
          class="cleanup-row"
          :class="{ 'is-selected': selectedCleanupPaths.includes(item.path) }"
        >
          <v-checkbox
            v-model="selectedCleanupPaths"
            :value="item.path"
            hide-details
            density="compact"
            color="primary"
          />
          <div class="cleanup-info">
            <div class="cleanup-name">{{ item.name }}</div>
            <div class="cleanup-path mono">{{ item.path }}</div>
          </div>
          <v-chip size="x-small" variant="tonal">{{ categoryLabel(item.category) }}</v-chip>
          <div class="cleanup-meta">
            <span class="mono">{{ formatBytes(item.bytes) }}</span>
            <span class="muted">{{ formatDateTime(item.modified_at) }}</span>
          </div>
          <v-btn
            size="x-small"
            variant="text"
            icon
            title="预览内容"
            @click="openLocalPreview(item.path)"
          >
            <v-icon size="16">mdi-eye-outline</v-icon>
          </v-btn>
        </div>
        <div v-if="!filteredCleanupItems.length" class="text-caption muted text-center py-6">
          当前分类下没有缓存文件
        </div>
      </div>
    </div>

    <v-dialog v-model="previewDialog" max-width="920">
      <v-card class="preview-dialog-card">
        <div class="preview-dialog-head">
          <div style="min-width: 0">
            <div class="preview-dialog-title">数据内容预览</div>
            <div class="preview-dialog-path mono" :title="previewPath">{{ previewPath }}</div>
          </div>
          <v-btn icon variant="text" size="small" @click="previewDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <div class="preview-dialog-body">
          <v-alert v-if="previewError" type="error" variant="tonal" density="compact">
            {{ previewError }}
          </v-alert>
          <v-skeleton-loader v-else-if="previewLoading" type="article" />
          <template v-else-if="previewData">
            <template v-if="previewData.kind === 'image'">
              <img :src="previewData.content" class="preview-dialog-image" alt="数据图片预览" />
              <div class="preview-dialog-meta">
                {{ previewData.mime }} · {{ formatBytes(previewData.size) }}
              </div>
            </template>
            <template v-else-if="previewData.kind === 'database'">
              <div class="preview-db-grid">
                <div v-for="[name, count] in dbTableEntries" :key="name" class="preview-db-card">
                  <div class="preview-db-count mono">{{ count }}</div>
                  <div class="preview-db-name">{{ name }}</div>
                </div>
              </div>
              <template v-if="previewData.recent_sessions?.length">
                <div class="preview-section-title">最近会话</div>
                <div class="preview-db-sessions">
                  <div
                    v-for="session in previewData.recent_sessions"
                    :key="session.id"
                    class="preview-db-session-row"
                  >
                    <div class="preview-db-session-title">
                      {{ session.title || session.umo }}
                    </div>
                    <div class="preview-db-session-meta">
                      <span class="mono">{{ session.id }}</span>
                      <span>{{ session.messages }} 条消息</span>
                    </div>
                  </div>
                </div>
              </template>
              <div class="preview-dialog-meta">SQLite · {{ formatBytes(previewData.size) }}</div>
            </template>
            <template v-else-if="previewData.kind === 'info'">
              <v-alert type="info" variant="tonal" density="compact">
                {{ previewData.message || '该文件不支持内容预览' }}
              </v-alert>
              <div class="preview-dialog-meta">
                {{ formatBytes(previewData.size) }}
                <span v-if="previewData.mime"> · {{ previewData.mime }}</span>
              </div>
            </template>
            <template v-else>
              <div v-if="previewData.truncated" class="preview-dialog-meta">
                内容过长，仅预览前 200,000 字节
              </div>
              <div
                v-if="previewData.kind === 'markdown'"
                class="preview-dialog-markdown markdown-body"
                v-html="renderMarkdown(previewData.content || '')"
              />
              <pre v-else class="preview-dialog-pre">{{ previewData.content }}</pre>
            </template>
          </template>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="cleanupDialog" max-width="620">
      <v-card class="confirm-dialog-card">
        <div class="confirm-dialog-head">
          <div>
            <div class="preview-dialog-title">确认清理缓存</div>
            <div class="preview-dialog-path">删除后的文件不可恢复，请确认选择</div>
          </div>
          <v-btn icon variant="text" size="small" @click="cleanupDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <div class="confirm-dialog-body">
          <v-alert type="warning" variant="tonal" density="compact" class="mb-3">
            将删除 {{ selectedCleanupPaths.length }} 个缓存文件，共
            {{ formatBytes(selectedCleanupBytes) }}。
          </v-alert>
          <div class="confirm-list">
            <div
              v-for="path in cleanupPreviewPaths"
              :key="path"
              class="confirm-list-row mono"
              :title="path"
            >
              {{ path }}
            </div>
            <div v-if="selectedCleanupPaths.length > cleanupPreviewPaths.length" class="confirm-list-more">
              … 还有 {{ selectedCleanupPaths.length - cleanupPreviewPaths.length }} 个文件
            </div>
          </div>
        </div>
        <div class="confirm-dialog-actions">
          <v-btn variant="text" :disabled="cleaning" @click="cleanupDialog = false">取消</v-btn>
          <v-btn color="error" :loading="cleaning" @click="doCleanup">确认清理</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="importDialog" max-width="580">
      <v-card class="confirm-dialog-card">
        <div class="confirm-dialog-head">
          <div>
            <div class="preview-dialog-title">确认导入数据</div>
            <div class="preview-dialog-path">{{ importFile?.name }}</div>
          </div>
          <v-btn icon variant="text" size="small" @click="importDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <div class="confirm-dialog-body">
          <v-alert type="warning" variant="tonal" density="compact" class="mb-3">
            导入会覆盖所选分类的当前数据；导入前会自动备份当前完整数据，导入完成后建议重启后端。
          </v-alert>
          <div class="confirm-label">将导入以下分类：</div>
          <div class="confirm-chip-list">
            <v-chip
              v-for="key in selectedImportCategories"
              :key="key"
              size="small"
              variant="tonal"
            >
              {{ importCategoryLabel(key) }}
            </v-chip>
          </div>
        </div>
        <div class="confirm-dialog-actions">
          <v-btn variant="text" :disabled="importing" @click="importDialog = false">取消</v-btn>
          <v-btn color="warning" :loading="importing" @click="doImport">确认导入</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { http, apiGet, apiPost } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/time'
import { renderMarkdown } from '@/utils/markdown'

interface ExportCategory {
  key: string
  label: string
  description: string
  path: string
  bytes: number
  files: number
  items: Array<{ path: string; bytes: number }>
}
interface StorageCategory {
  key: string
  path: string
  bytes: number
  files: number
  readonly?: boolean
}
interface StorageStats {
  categories: StorageCategory[]
  total_bytes: number
  total_files: number
}
interface CleanupItem {
  path: string
  category: string
  name: string
  bytes: number
  modified_at: number
}
interface CleanupData {
  items: CleanupItem[]
  total_files: number
  total_bytes: number
  truncated: boolean
}
interface ImportCategory {
  key: string
  label: string
  description: string
  files: number
  bytes: number
  items: Array<{ path: string; bytes: number }>
}
interface ImportPreview {
  manifest: Record<string, any>
  categories: ImportCategory[]
  total_files: number
  total_bytes: number
}
interface ImportResult {
  imported: boolean
  replaced: string[]
  backup_path?: string
  restart_required: boolean
}

const ui = useUiStore()
const loading = ref(false)
const message = ref<{ type: 'success' | 'error' | 'info'; text: string } | null>(null)

const exportOptions = ref<ExportCategory[]>([])
const selectedExportCategories = ref<string[]>([])
const exporting = ref(false)

const storage = ref<StorageStats>({ categories: [], total_bytes: 0, total_files: 0 })
const cleanupData = reactive<CleanupData>({
  items: [],
  total_files: 0,
  total_bytes: 0,
  truncated: false,
})
const cleanupItems = computed(() => cleanupData.items)
const cleanupFilter = ref('ALL')
const selectedCleanupPaths = ref<string[]>([])
const cleaning = ref(false)

const importInput = ref<HTMLInputElement | null>(null)
const importFile = ref<File | null>(null)
const importPreview = ref<ImportPreview | null>(null)
const selectedImportCategories = ref<string[]>([])
const previewingImport = ref(false)
const importing = ref(false)
const importResult = ref<ImportResult | null>(null)
const cleanupDialog = ref(false)
const importDialog = ref(false)
const cleanupPreviewPaths = computed(() => selectedCleanupPaths.value.slice(0, 20))
const expandedExport = ref<string[]>([])
const expandedImport = ref<string[]>([])
const previewDialog = ref(false)
const previewLoading = ref(false)
const previewError = ref('')
const previewPath = ref('')
const previewData = ref<Record<string, any> | null>(null)
const dbTableEntries = computed(() =>
  Object.entries(previewData.value?.tables || {}) as Array<[string, number]>,
)

const cleanupCategories = computed(() =>
  storage.value.categories.filter((cat) => !cat.readonly),
)
const filteredCleanupItems = computed(() =>
  cleanupFilter.value === 'ALL'
    ? cleanupData.items
    : cleanupData.items.filter((item) => item.category === cleanupFilter.value),
)
const selectedCleanupBytes = computed(() => {
  const wanted = new Set(selectedCleanupPaths.value)
  return cleanupData.items
    .filter((item) => wanted.has(item.path))
    .reduce((sum, item) => sum + item.bytes, 0)
})


function importCategoryLabel(key: string) {
  return (
    importPreview.value?.categories.find((cat) => cat.key === key)?.label || key
  )
}

function categoryLabel(key: string) {
  return (
    {
      temp: '临时文件',
      downloads: '下载视频',
      public: '推送图片',
      backups: '备份文件',
      incoming: '入站附件',
    }[key] || key
  )
}

function formatBytes(bytes?: number) {
  const value = Number(bytes || 0)
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(2)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

function toggleAllExport(selectAll: boolean) {
  selectedExportCategories.value = selectAll ? exportOptions.value.map((cat) => cat.key) : []
}

function toggleAllImport(selectAll: boolean) {
  selectedImportCategories.value = selectAll && importPreview.value
    ? importPreview.value.categories.map((cat) => cat.key)
    : []
}

function selectVisibleCleanup(selectAll: boolean) {
  const visible = filteredCleanupItems.value.map((item) => item.path)
  if (selectAll) {
    selectedCleanupPaths.value = Array.from(new Set([...selectedCleanupPaths.value, ...visible]))
  } else {
    selectedCleanupPaths.value = []
  }
}

function isExpanded(list: string[], key: string) {
  return list.includes(key)
}

function toggleExpand(list: string[], key: string) {
  const idx = list.indexOf(key)
  if (idx >= 0) list.splice(idx, 1)
  else list.push(key)
}

async function openExportPreview(path: string) {
  previewPath.value = path
  previewDialog.value = true
  previewLoading.value = true
  previewError.value = ''
  previewData.value = null
  try {
    previewData.value = await apiGet<Record<string, any>>('/data/preview', { path })
  } catch (err) {
    previewError.value = err instanceof Error ? err.message : String(err)
  } finally {
    previewLoading.value = false
  }
}

async function openLocalPreview(path: string) {
  await openExportPreview(path)
}

async function openImportPreview(path: string) {
  if (!importFile.value) return
  previewPath.value = path
  previewDialog.value = true
  previewLoading.value = true
  previewError.value = ''
  previewData.value = null
  try {
    const buffer = await importFile.value.arrayBuffer()
    previewData.value = (await http.post('/data/import/preview-content', buffer, {
      params: { path },
      headers: { 'Content-Type': 'application/zip' },
      timeout: 300000,
    })) as unknown as Record<string, any>
  } catch (err) {
    previewError.value = err instanceof Error ? err.message : String(err)
  } finally {
    previewLoading.value = false
  }
}

async function loadAll() {
  loading.value = true
  try {
    const [options, stats, cleanup] = await Promise.all([
      apiGet<ExportCategory[]>('/data/export/options'),
      apiGet<StorageStats>('/data/storage'),
      apiGet<CleanupData>('/data/cleanup/items', { limit: 2000 }),
    ])
    exportOptions.value = options
    storage.value = stats
    const existing = new Set(selectedExportCategories.value)
    selectedExportCategories.value =
      existing.size > 0
        ? options.map((cat) => cat.key).filter((key) => existing.has(key))
        : options.map((cat) => cat.key)
    Object.assign(cleanupData, cleanup)
    const paths = new Set(cleanupData.items.map((item) => item.path))
    selectedCleanupPaths.value = selectedCleanupPaths.value.filter((path) => paths.has(path))
  } catch (err) {
    message.value = { type: 'error', text: err instanceof Error ? err.message : String(err) }
  } finally {
    loading.value = false
  }
}

async function exportData() {
  if (!selectedExportCategories.value.length) return
  exporting.value = true
  message.value = null
  try {
    const blob = (await http.get('/data/export', {
      params: { categories: selectedExportCategories.value.join(',') },
      responseType: 'blob',
      timeout: 300000,
    })) as unknown as Blob
    const url = URL.createObjectURL(blob)
    const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `alice_agent_backup_${stamp}.zip`
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(url)
    message.value = { type: 'success', text: '已导出所选数据并开始下载。' }
    ui.notify('数据导出完成')
  } catch (err) {
    message.value = { type: 'error', text: err instanceof Error ? err.message : String(err) }
  } finally {
    exporting.value = false
  }
}

function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  importFile.value = input.files?.[0] || null
  importPreview.value = null
  importResult.value = null
  selectedImportCategories.value = []
  if (importFile.value) void previewImportFile()
}

async function previewImportFile() {
  if (!importFile.value) return
  previewingImport.value = true
  message.value = null
  importPreview.value = null
  try {
    const buffer = await importFile.value.arrayBuffer()
    importPreview.value = (await http.post('/data/import/preview', buffer, {
      headers: { 'Content-Type': 'application/zip' },
      timeout: 300000,
    })) as unknown as ImportPreview
    selectedImportCategories.value = importPreview.value.categories.map((cat) => cat.key)
  } catch (err) {
    message.value = { type: 'error', text: err instanceof Error ? err.message : String(err) }
  } finally {
    previewingImport.value = false
  }
}

function importData() {
  if (!importFile.value || !importPreview.value) return
  if (!selectedImportCategories.value.length) return
  importDialog.value = true
}

async function doImport() {
  if (!importFile.value || !importPreview.value) return
  importing.value = true
  message.value = null
  importResult.value = null
  try {
    const buffer = await importFile.value.arrayBuffer()
    const res = (await http.post('/data/import', buffer, {
      params: { categories: selectedImportCategories.value.join(',') },
      headers: { 'Content-Type': 'application/zip' },
      timeout: 300000,
    })) as unknown as ImportResult
    importDialog.value = false
    importResult.value = res
    message.value = { type: 'success', text: '所选分类数据导入完成。' }
    ui.notify('数据导入完成')
    await loadAll()
  } catch (err) {
    importDialog.value = false
    message.value = { type: 'error', text: err instanceof Error ? err.message : String(err) }
    ui.notify(message.value.text, 'error')
  } finally {
    importing.value = false
  }
}

function cleanupSelected() {
  if (!selectedCleanupPaths.value.length) return
  cleanupDialog.value = true
}

async function doCleanup() {
  if (!selectedCleanupPaths.value.length) return
  cleaning.value = true
  message.value = null
  try {
    const res = await apiPost<{ freed_bytes: number; removed_files: number }>('/data/cleanup', {
      paths: selectedCleanupPaths.value,
    })
    cleanupDialog.value = false
    selectedCleanupPaths.value = []
    message.value = {
      type: 'success',
      text: `已清理 ${res.removed_files} 个文件，释放 ${formatBytes(res.freed_bytes)}。`,
    }
    ui.notify('缓存已清理')
    await loadAll()
  } catch (err) {
    cleanupDialog.value = false
    message.value = { type: 'error', text: err instanceof Error ? err.message : String(err) }
  } finally {
    cleaning.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.data-transfer-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-bottom: 16px;
}
.data-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.data-card-head {
  display: flex;
  align-items: center;
  gap: 12px;
}
.data-card-icon {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 14px;
  flex-shrink: 0;
}
.data-card-icon--export {
  background: rgba(var(--v-theme-primary), 0.12);
  color: rgb(var(--v-theme-primary));
}
.data-card-icon--import {
  background: rgba(var(--v-theme-warning), 0.16);
  color: rgb(var(--v-theme-warning));
}
.data-card-title {
  font-size: 0.98rem;
  font-weight: 600;
}
.data-card-subtitle {
  color: var(--alice-subtle);
  font-size: 11.5px;
  margin-top: 2px;
}
.data-card-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.select-all-row {
  display: flex;
  align-items: center;
  gap: 4px;
}
.category-list {
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  overflow: hidden;
}
.category-block {
  border-bottom: 1px solid var(--alice-border);
}
.category-block:last-child {
  border-bottom: 0;
}
.category-row {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) auto 30px;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
}
.category-items {
  border-top: 1px dashed var(--alice-border);
  background: rgba(var(--v-theme-on-surface), 0.02);
  padding: 4px 10px 6px 40px;
}
.category-item-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 3px 0;
  border-bottom: 1px solid rgba(var(--alice-border), 0.5);
}
.category-item-row:last-child {
  border-bottom: 0;
}
.item-path {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 10.5px;
}
.item-size {
  font-size: 10px;
  white-space: nowrap;
}
.category-items-note {
  color: var(--alice-subtle);
  font-size: 10.5px;
  padding: 4px 0 1px;
}
.category-info {
  min-width: 0;
}
.category-name {
  font-size: 12px;
  font-weight: 500;
}
.category-desc {
  color: var(--alice-subtle);
  font-size: 10.5px;
  line-height: 1.4;
}
.category-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 1px;
  color: var(--alice-subtle);
  font-size: 10.5px;
  white-space: nowrap;
}
.data-card-footer {
  display: flex;
  justify-content: flex-end;
}
.import-file-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.hidden-file-input {
  display: none;
}
.import-manifest {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  padding: 7px 10px;
  border-radius: 10px;
  background: rgba(var(--v-theme-primary), 0.05);
  color: var(--alice-subtle);
  font-size: 11px;
}
.import-detail {
  margin-top: 4px;
  font-size: 11px;
  word-break: break-all;
}
.cache-card {
  gap: 10px;
}
.cache-summary {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
}
.cache-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.cache-filters,
.cache-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.filter-count {
  margin-left: 4px;
  opacity: 0.7;
  font-size: 10.5px;
}
.cleanup-list {
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  overflow: hidden;
  max-height: 420px;
  overflow-y: auto;
}
.cleanup-row {
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr) auto auto 28px;
  align-items: center;
  gap: 10px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--alice-border);
  transition: background-color 0.12s ease;
}
.cleanup-row:last-child {
  border-bottom: 0;
}
.cleanup-row.is-selected {
  background: rgba(var(--v-theme-primary), 0.05);
}
.cleanup-info {
  min-width: 0;
}
.cleanup-name {
  font-size: 12px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cleanup-path {
  color: var(--alice-subtle);
  font-size: 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cleanup-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  font-size: 10.5px;
  white-space: nowrap;
}
.preview-dialog-card {
  border-radius: 18px;
  overflow: hidden;
}
.preview-dialog-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--alice-border);
}
.preview-dialog-title {
  font-size: 0.98rem;
  font-weight: 600;
}
.preview-dialog-path {
  margin-top: 2px;
  color: var(--alice-subtle);
  font-size: 10.5px;
  word-break: break-all;
}
.preview-dialog-body {
  padding: 16px 18px 20px;
  max-height: 70vh;
  overflow-y: auto;
}
.preview-dialog-image {
  display: block;
  max-width: 100%;
  max-height: 55vh;
  margin: 0 auto 10px;
  border-radius: 12px;
  border: 1px solid var(--alice-border);
  object-fit: contain;
  background: rgba(var(--v-theme-on-surface), 0.03);
}
.preview-dialog-pre {
  margin: 0;
  padding: 12px 14px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.035);
  border: 1px solid var(--alice-border);
  font-family: var(--alice-font-mono);
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 56vh;
  overflow: auto;
}
.preview-dialog-markdown {
  padding: 12px 14px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.025);
  border: 1px solid var(--alice-border);
  font-size: 13px;
  line-height: 1.6;
  max-height: 56vh;
  overflow: auto;
}
.preview-dialog-meta {
  margin-top: 8px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.preview-db-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(135px, 1fr));
  gap: 8px;
  margin-bottom: 14px;
}
.preview-db-card {
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid var(--alice-border);
  background: rgba(var(--v-theme-on-surface), 0.03);
}
.preview-db-count {
  font-size: 16px;
  font-weight: 700;
  color: rgb(var(--v-theme-primary));
}
.preview-db-name {
  margin-top: 2px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.preview-section-title {
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 6px;
}
.preview-db-sessions {
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  overflow: hidden;
}
.preview-db-session-row {
  padding: 7px 10px;
  border-bottom: 1px solid var(--alice-border);
}
.preview-db-session-row:last-child {
  border-bottom: 0;
}
.preview-db-session-title {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.preview-db-session-meta {
  margin-top: 2px;
  display: flex;
  gap: 8px;
  color: var(--alice-subtle);
  font-size: 10px;
}
.confirm-dialog-card {
  border-radius: 18px;
  overflow: hidden;
}
.confirm-dialog-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--alice-border);
}
.confirm-dialog-body {
  padding: 16px 18px;
}
.confirm-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 10px 18px 16px;
}
.confirm-list {
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  overflow: hidden;
  max-height: 220px;
  overflow-y: auto;
}
.confirm-list-row {
  padding: 4px 10px;
  border-bottom: 1px solid var(--alice-border);
  font-size: 10.5px;
  color: var(--alice-subtle);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.confirm-list-row:last-child {
  border-bottom: 0;
}
.confirm-list-more {
  padding: 6px 10px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.confirm-label {
  font-size: 11.5px;
  color: var(--alice-subtle);
  margin-bottom: 8px;
}
.confirm-chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
@media (max-width: 1000px) {
  .data-transfer-grid {
    grid-template-columns: 1fr;
  }
}
</style>
