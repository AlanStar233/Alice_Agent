<template>
  <v-card class="section-card config-section-card">
    <div class="config-section-head">
      <div>
        <h3 class="text-h6 font-weight-semibold mb-1">上下文文件</h3>
        <div class="page-subtitle" style="margin-top: 0">
          直接粘贴 Markdown，指定文件类型（AGENTS.md / SOUL.md 等）；保存后自动注入 System
          Prompt 的项目上下文段，并随对话生效
          {{ botId ? '（当前仅对所选机器人生效）' : '（全局默认模板，新机器人首次创建时会复制一份）' }}
        </div>
      </div>
      <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">新建上下文文件</v-btn>
    </div>

    <div class="pa-5">
      <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
        {{ error }}
      </v-alert>

      <v-skeleton-loader v-if="loading" type="list-item-two-line" />

      <div v-else-if="!files.length" class="context-empty">
        <v-icon size="40" color="medium-emphasis">mdi-file-document-edit-outline</v-icon>
        <div class="text-body-2 font-weight-medium mt-3">还没有上下文文件</div>
        <div class="text-caption muted mt-1">
          点击「新建上下文文件」，选择 AGENTS.md / SOUL.md 等类型，粘贴 Markdown 即可
        </div>
      </div>

      <div v-else class="context-file-list">
        <div v-for="file in files" :key="file.name" class="context-file-row">
          <div class="context-file-icon">
            <v-icon size="20">{{ iconFor(file.name) }}</v-icon>
          </div>
          <div class="context-file-main">
            <div class="d-flex align-center ga-2 flex-wrap">
              <span class="mono font-weight-semibold">{{ file.name }}</span>
              <v-chip size="x-small" variant="tonal" color="primary">
                {{ typeLabel(file.name) }}
              </v-chip>
            </div>
            <div class="context-file-preview">
              {{ file.preview || '（空文件）' }}
            </div>
          </div>
          <div class="context-file-meta text-caption muted">
            <span>{{ formatSize(file.size) }}</span>
            <span>{{ formatDateTime(file.updated_at) }}</span>
          </div>
          <div class="context-file-actions">
            <v-btn size="small" variant="tonal" prepend-icon="mdi-pencil-outline" @click="openEdit(file)">
              编辑
            </v-btn>
            <v-btn size="small" variant="text" color="error" @click="askDelete(file)">
              删除
            </v-btn>
          </div>
        </div>
      </div>
    </div>

    <v-dialog v-model="editorDialog" max-width="1180" :fullscreen="false">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">
              {{ editingName ? `编辑 ${editingName}` : '新建上下文文件' }}
            </div>
            <div class="field-hint">支持 Markdown 格式，右侧实时解析预览</div>
          </div>
          <v-btn icon variant="text" size="small" @click="editorDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>

        <v-alert v-if="dialogError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ dialogError }}
        </v-alert>

        <div class="d-flex flex-wrap ga-3 align-start mb-3">
          <v-select
            :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
            v-model="selectedType"
            :items="typeOptions"
            label="文件类型"
            :disabled="Boolean(editingName)"
            hide-details
            style="max-width: 380px"
          />
          <v-text-field
            v-if="!editingName && selectedType === '__custom__'"
            v-model="customName"
            label="自定义文件名"
            placeholder="例如 RULES.md / PROMPT.md"
            hide-details
            style="max-width: 280px"
          />
          <div v-if="typeDescription" class="field-hint" style="flex: 1; min-width: 240px; padding-top: 8px">
            {{ typeDescription }}
          </div>
        </div>

        <div class="md-editor">
          <div class="md-pane">
            <div class="md-pane-head">
              <span><v-icon size="15" class="mr-1">mdi-pencil-outline</v-icon>Markdown 编辑</span>
              <span class="text-caption muted">{{ content.length }} 字符</span>
            </div>
            <textarea
              v-model="content"
              class="md-textarea"
              spellcheck="false"
              placeholder="# 标题&#10;&#10;在这里粘贴或输入 Markdown 内容...&#10;&#10;- 支持标题、列表、代码块、表格、引用等"
            />
          </div>
          <div class="md-pane">
            <div class="md-pane-head">
              <span><v-icon size="15" class="mr-1">mdi-eye-outline</v-icon>实时预览</span>
              <span class="text-caption muted">Markdown 解析</span>
            </div>
            <div class="md-preview">
              <div v-if="content.trim()" class="markdown-body" v-html="renderedHtml" />
              <div v-else class="text-caption muted text-center py-8">
                在左侧输入 Markdown，这里会实时显示排版效果
              </div>
            </div>
          </div>
        </div>

        <div class="d-flex ga-2 justify-end mt-5">
          <v-btn variant="text" @click="editorDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="saving" @click="save">保存上下文文件</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <ConfirmDialog
      v-model="deleteDialog"
      title="删除上下文文件"
      :message="`确认删除上下文文件 ${deleteTarget?.name || ''}？`"
      :detail="deleteTarget?.name"
      :loading="deleting"
      @confirm="confirmDelete"
    />
  </v-card>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { apiDelete, apiGet, apiPut } from '@/api/client'
import ConfirmDialog from '@/components/common/ConfirmDialog.vue'
import { useUiStore } from '@/stores/ui'
import { renderMarkdown } from '@/utils/markdown'
import { formatDateTime } from '@/utils/time'

interface ContextFileMeta {
  name: string
  size: number
  updated_at: number
  preview?: string
}

interface ContextFileType {
  name: string
  label: string
  description: string
}

const props = withDefaults(defineProps<{ botId?: string }>(), { botId: undefined })
const emit = defineEmits<{ (e: 'changed'): void }>()
const ui = useUiStore()
const files = ref<ContextFileMeta[]>([])
const types = ref<ContextFileType[]>([])
const loading = ref(true)
const error = ref('')

const editorDialog = ref(false)
const editingName = ref('')
const selectedType = ref('AGENTS.md')
const customName = ref('')
const content = ref('')
const saving = ref(false)
const dialogError = ref('')
const deleteDialog = ref(false)
const deleteTarget = ref<ContextFileMeta | null>(null)
const deleting = ref(false)

const typeOptions = computed(() => [
  ...types.value.map((t) => ({ title: t.label, value: t.name })),
  { title: '自定义文件名（.md）', value: '__custom__' },
])

const typeDescription = computed(() => {
  if (editingName.value) {
    return (
      types.value.find((t) => t.name === editingName.value)?.description ||
      '自定义上下文文件，将按文件名注入模型上下文。'
    )
  }
  if (selectedType.value === '__custom__') {
    return '自定义文件名需以 .md 结尾，例如 RULES.md / PROMPT.md'
  }
  return types.value.find((t) => t.name === selectedType.value)?.description || ''
})

const renderedHtml = computed(() => renderMarkdown(content.value))

const finalName = computed(() => {
  if (editingName.value) return editingName.value
  if (selectedType.value === '__custom__') {
    let name = customName.value.trim()
    if (name && !name.toLowerCase().endsWith('.md')) name += '.md'
    return name
  }
  return selectedType.value
})

function iconFor(name: string) {
  if (name === 'SOUL.md') return 'mdi-heart-pulse'
  if (name === 'USER.md') return 'mdi-account-outline'
  if (name === 'AGENTS.md') return 'mdi-clipboard-text-outline'
  if (name === 'CLAUDE.md') return 'mdi-notebook-outline'
  return 'mdi-file-document-outline'
}

function typeLabel(name: string) {
  const found = types.value.find((t) => t.name === name)
  if (!found) return '自定义上下文'
  return found.label.split('·')[1]?.trim() || '上下文文件'
}

function formatSize(size?: number) {
  if (!size) return '0 B'
  if (size < 1024) return `${size} B`
  return `${(size / 1024).toFixed(1)} KB`
}

function scopedUrl(path: string) {
  if (!props.botId) return path
  const sep = path.includes('?') ? '&' : '?'
  return `${path}${sep}bot_id=${encodeURIComponent(props.botId)}`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [fileRes, typeRes] = await Promise.all([
      apiGet<ContextFileMeta[]>(scopedUrl('/context-files')),
      apiGet<ContextFileType[]>('/meta/context-file-types'),
    ])
    files.value = fileRes
    types.value = typeRes
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingName.value = ''
  selectedType.value = types.value[0]?.name || 'AGENTS.md'
  customName.value = ''
  content.value = ''
  dialogError.value = ''
  editorDialog.value = true
}

async function openEdit(file: ContextFileMeta) {
  dialogError.value = ''
  try {
    const detail = await apiGet<{ name: string; content: string }>(
      scopedUrl(`/context-files/${encodeURIComponent(file.name)}`),
    )
    editingName.value = file.name
    selectedType.value = types.value.some((t) => t.name === file.name)
      ? file.name
      : '__custom__'
    customName.value = file.name
    content.value = detail.content
    editorDialog.value = true
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function save() {
  dialogError.value = ''
  const name = finalName.value
  if (!name) {
    dialogError.value = '请选择文件类型或填写自定义文件名'
    return
  }
  saving.value = true
  try {
    await apiPut(scopedUrl(`/context-files/${encodeURIComponent(name)}`), { content: content.value })
    editorDialog.value = false
    ui.notify(`上下文文件 ${name} 已保存`)
    await load()
    emit('changed')
  } catch (err) {
    dialogError.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

function askDelete(file: ContextFileMeta) {
  deleteTarget.value = file
  deleteDialog.value = true
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  const name = deleteTarget.value.name
  deleting.value = true
  try {
    await apiDelete(scopedUrl(`/context-files/${encodeURIComponent(name)}`))
    deleteDialog.value = false
    deleteTarget.value = null
    ui.notify('上下文文件已删除')
    await load()
    emit('changed')
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deleting.value = false
  }
}

watch(
  () => props.botId,
  () => {
    void load()
  },
  { immediate: true },
)
</script>

<style scoped>
.context-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 36px 16px;
}
.context-file-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.context-file-row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 16px;
  background: rgb(var(--v-theme-surface));
  transition: border-color 0.18s ease, background-color 0.18s ease;
}
.context-file-row:hover {
  border-color: rgba(var(--v-theme-primary), 0.4);
  background: rgba(var(--v-theme-primary), 0.025);
}
.context-file-icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: var(--alice-soft);
  color: rgb(var(--v-theme-primary));
  flex-shrink: 0;
}
.context-file-main {
  flex: 1;
  min-width: 0;
}
.context-file-preview {
  margin-top: 4px;
  color: var(--alice-muted);
  font-size: 12px;
  line-height: 1.5;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.context-file-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  white-space: nowrap;
  flex-shrink: 0;
}
.context-file-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.md-editor {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.md-pane {
  border: 1px solid var(--alice-border);
  border-radius: 16px;
  overflow: hidden;
  background: rgb(var(--v-theme-surface));
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.md-pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 9px 14px;
  background: rgba(var(--v-theme-primary), 0.05);
  border-bottom: 1px solid var(--alice-border);
  font-size: 12px;
  font-weight: 600;
  color: rgba(var(--v-theme-on-surface), 0.78);
}
.md-textarea {
  width: 100%;
  height: 55vh;
  border: 0;
  outline: none;
  resize: none;
  padding: 16px;
  background: transparent;
  color: rgb(var(--v-theme-on-surface));
  font-family: var(--alice-font-mono);
  font-size: 13px;
  line-height: 1.65;
}
.md-preview {
  height: 55vh;
  overflow-y: auto;
  padding: 16px 18px;
}

@media (max-width: 900px) {
  .context-file-row {
    flex-wrap: wrap;
  }
  .context-file-meta {
    align-items: flex-start;
    flex-direction: row;
    gap: 8px;
    width: 100%;
    padding-left: 52px;
  }
  .context-file-actions {
    width: 100%;
    padding-left: 52px;
    justify-content: flex-end;
  }
  .md-editor {
    grid-template-columns: 1fr;
  }
  .md-textarea,
  .md-preview {
    height: 36vh;
  }
}
</style>
