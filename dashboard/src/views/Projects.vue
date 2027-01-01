<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">项目</h2>
        <div class="page-subtitle">
          Chat Projects：绑定工作目录与项目指令，在实时聊天中按项目管理会话与文件
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">创建项目</v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <v-row>
      <v-col v-for="project in projects" :key="project.id" cols="12" md="6" lg="4">
        <v-card class="section-card pa-5 project-card">
          <div class="d-flex justify-space-between align-start ga-3">
            <div style="min-width: 0">
              <div class="d-flex align-center ga-2">
                <div class="project-icon">
                  <v-icon size="18" color="primary">mdi-folder-account-outline</v-icon>
                </div>
                <div class="project-name">{{ project.name }}</div>
              </div>
              <div class="text-caption muted mt-2 project-desc">
                {{ project.description || '暂无描述' }}
              </div>
            </div>
            <v-chip size="x-small" variant="tonal" color="primary">
              {{ project.session_count || 0 }} 个会话
            </v-chip>
          </div>
          <div class="project-path mono mt-3" :title="project.workspace_path">
            <v-icon size="13" class="mr-1">mdi-folder-outline</v-icon>
            {{ project.workspace_path || '默认工作区' }}
          </div>
          <div v-if="project.model_id" class="text-caption muted mt-2 mono">
            模型：{{ project.model_id }}
          </div>
          <div class="d-flex flex-wrap ga-2 mt-4">
            <v-btn
              size="small"
              color="primary"
              variant="tonal"
              prepend-icon="mdi-chat-processing-outline"
              @click="openChat(project)"
            >
              打开聊天
            </v-btn>
            <v-btn size="small" variant="tonal" prepend-icon="mdi-folder-eye-outline" @click="openWorkspace(project)">
              工作区 / 会话
            </v-btn>
            <v-btn size="small" variant="text" @click="openEdit(project)">编辑</v-btn>
            <v-spacer />
            <v-btn size="small" variant="text" color="error" @click="deleteTarget = project">
              删除
            </v-btn>
          </div>
        </v-card>
      </v-col>
      <v-col v-if="!projects.length && !loading" cols="12">
        <v-card class="section-card pa-8 text-center muted">
          还没有项目。创建项目后可以绑定工作目录、项目指令和默认模型，并在实时聊天中按项目管理会话。
        </v-card>
      </v-col>
    </v-row>

    <div class="mt-4">
      <ConfigSectionForm section-key="projects" />
    </div>

    <!-- Create / edit project -->
    <v-dialog v-model="dialog" max-width="720">
      <v-card class="pa-6">
        <div class="text-h6 mb-4">{{ editingId ? '编辑项目' : '创建项目' }}</div>
        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>
        <v-text-field v-model="form.name" label="项目名称" variant="outlined" density="comfortable" class="mb-3" />
        <v-text-field
          v-model="form.description"
          label="项目描述"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />
        <v-text-field
          v-model="form.workspace_dir"
          label="工作目录（相对工作区根目录或绝对路径，留空使用默认工作区）"
          variant="outlined"
          density="comfortable"
          hide-details
          placeholder="workspace/project"
          class="mb-3"
        />
        <v-select
          v-model="form.model_id"
          :items="modelItems"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          label="默认模型（留空跟随全局默认）"
          variant="outlined"
          density="comfortable"
          hide-details
          clearable
          class="mb-3"
        />
        <v-textarea
          v-model="form.system_prompt"
          label="项目指令（追加到 System Prompt）"
          variant="outlined"
          density="comfortable"
          hide-details
          rows="4"
          auto-grow
          class="mb-4"
        />
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn color="primary" :loading="saving" @click="save">保存项目</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <!-- Workspace / sessions manager -->
    <v-dialog v-model="managerDialog" max-width="980">
      <v-card class="pa-6 d-flex flex-column" style="max-height: 88vh">
        <div class="d-flex justify-space-between align-start gap-3 mb-2">
          <div style="min-width: 0">
            <div class="text-h6 font-weight-semibold">{{ activeProject?.name }}</div>
            <div class="text-caption muted mono">{{ activeProject?.workspace_path }}</div>
          </div>
          <v-btn icon variant="text" size="small" @click="managerDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-tabs v-model="managerTab" density="compact" class="mb-3">
          <v-tab value="files">工作区文件</v-tab>
          <v-tab value="sessions">项目会话</v-tab>
        </v-tabs>

        <div v-if="managerTab === 'files'" class="project-workspace-files">
          <div class="d-flex align-center ga-2 mb-2 flex-wrap">
            <v-btn
              size="small"
              variant="text"
              prepend-icon="mdi-arrow-up"
              :disabled="!currentFilePath"
              @click="navigateUp"
            >
              上一级
            </v-btn>
            <span class="mono text-caption muted">/{{ currentFilePath }}</span>
            <v-spacer />
            <v-btn size="small" variant="text" prepend-icon="mdi-refresh" @click="loadFiles(currentFilePath)">
              刷新目录
            </v-btn>
          </div>
          <v-alert v-if="filesError" type="error" variant="tonal" density="compact" class="mb-2">
            {{ filesError }}
          </v-alert>
          <div class="project-file-list">
            <div v-for="entry in fileEntries" :key="entry.path" class="project-file-row">
              <button type="button" class="project-file-main" @click="onFileClick(entry)">
                <v-icon size="18" :color="entry.is_dir ? 'primary' : undefined">
                  {{ entry.is_dir ? 'mdi-folder-outline' : 'mdi-file-outline' }}
                </v-icon>
                <span class="project-file-name" :class="{ mono: !entry.is_dir }">{{ entry.name }}</span>
              </button>
              <span v-if="!entry.is_dir" class="text-caption muted mono">{{ formatBytes(entry.size) }}</span>
              <v-btn
                v-if="!entry.is_dir"
                size="x-small"
                variant="text"
                icon="mdi-download-outline"
                title="下载"
                :href="downloadUrl(entry.path)"
                target="_blank"
              />
            </div>
            <div v-if="!fileEntries.length" class="text-center muted py-8 text-caption">
              目录为空
            </div>
          </div>
        </div>

        <div v-else class="project-session-list">
          <div class="d-flex justify-content-between align-center mb-2">
            <span class="text-caption muted">共 {{ projectSessions.length }} 个会话</span>
            <v-btn
              size="small"
              color="primary"
              variant="tonal"
              prepend-icon="mdi-plus"
              @click="createProjectSession"
            >
              新建项目会话
            </v-btn>
          </div>
          <div v-for="session in projectSessions" :key="session.id" class="project-session-row">
            <div style="min-width: 0">
              <div class="font-weight-medium">
                {{ session.alias || session.title || session.id }}
              </div>
              <div class="mono text-caption muted">{{ session.id }} · {{ session.message_count || 0 }} 条消息</div>
            </div>
            <div class="d-flex align-center ga-1">
              <span class="text-caption muted">{{ formatDateTime(session.updated_at) }}</span>
              <v-btn size="small" variant="text" color="primary" @click="openChat(activeProject!, session.id)">
                打开
              </v-btn>
            </div>
          </div>
          <div v-if="!projectSessions.length" class="text-center muted py-8 text-caption">
            该项目还没有会话，可在实时聊天中选择项目后开始新对话
          </div>
        </div>
      </v-card>
    </v-dialog>

    <!-- File preview -->
    <v-dialog v-model="previewDialog" max-width="900">
      <v-card class="pa-5">
        <div class="d-flex justify-space-between align-center mb-3">
          <div class="mono text-body-2">{{ previewPath }}</div>
          <v-btn icon variant="text" size="small" @click="previewDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <div v-if="previewKind === 'image'">
          <img :src="previewContent" class="project-preview-image" alt="图片预览" />
        </div>
        <div v-else-if="previewKind === 'text'">
          <pre class="project-preview-text">{{ previewContent }}</pre>
        </div>
        <div v-else class="text-caption muted py-6">二进制文件暂不支持在线预览，请下载查看。</div>
      </v-card>
    </v-dialog>

    <!-- Delete confirm -->
    <v-dialog :model-value="Boolean(deleteTarget)" max-width="460">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">删除项目</div>
        <div class="text-body-2 muted mb-4">
          确认删除项目「{{ deleteTarget?.name }}」？项目会话会保留，但不再归属该项目。
        </div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="deleteTarget = null">取消</v-btn>
          <v-btn color="error" :loading="deleting" @click="removeProject">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiDelete, apiGet, apiPatch, apiPost } from '@/api/client'
import ConfigSectionForm from '@/components/common/ConfigSectionForm.vue'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/time'

interface Project {
  id: string
  name: string
  description?: string
  workspace_dir?: string
  workspace_path?: string
  system_prompt?: string
  model_id?: string
  session_count?: number
}
interface Session {
  id: string
  title?: string
  alias?: string
  message_count?: number
  updated_at?: number
  project_id?: string
}
interface FileEntry {
  name: string
  path: string
  is_dir: boolean
  size: number
  modified?: number
}

const router = useRouter()
const ui = useUiStore()
const projects = ref<Project[]>([])
const loading = ref(true)
const error = ref('')
const dialog = ref(false)
const saving = ref(false)
const editingId = ref('')
const formError = ref('')
const form = reactive({
  name: '',
  description: '',
  workspace_dir: '',
  system_prompt: '',
  model_id: '',
})
const modelItems = ref<Array<{ title: string; value: string }>>([])

const managerDialog = ref(false)
const managerTab = ref<'files' | 'sessions'>('files')
const activeProject = ref<Project | null>(null)
const projectSessions = ref<Session[]>([])
const currentFilePath = ref('')
const fileEntries = ref<FileEntry[]>([])
const filesError = ref('')
const previewDialog = ref(false)
const previewPath = ref('')
const previewKind = ref('')
const previewContent = ref('')
const deleteTarget = ref<Project | null>(null)
const deleting = ref(false)

function formatBytes(size: number): string {
  if (!size) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    projects.value = await apiGet<Project[]>('/chat-projects')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function loadModels() {
  try {
    const res = await apiGet<{ models: Array<{ id: string; model_type?: string; enable?: boolean }> }>(
      '/providers',
    )
    modelItems.value = (res.models || [])
      .filter((m) => (m.model_type || 'chat') === 'chat' && m.enable !== false)
      .map((m) => ({ title: m.id, value: m.id }))
  } catch {
    modelItems.value = []
  }
}

function openCreate() {
  editingId.value = ''
  form.name = ''
  form.description = ''
  form.workspace_dir = ''
  form.system_prompt = ''
  form.model_id = ''
  formError.value = ''
  dialog.value = true
}

function openEdit(project: Project) {
  editingId.value = project.id
  form.name = project.name
  form.description = project.description || ''
  form.workspace_dir = project.workspace_dir || ''
  form.system_prompt = project.system_prompt || ''
  form.model_id = project.model_id || ''
  formError.value = ''
  dialog.value = true
}

async function save() {
  saving.value = true
  formError.value = ''
  const payload = {
    name: form.name,
    description: form.description,
    workspace_dir: form.workspace_dir,
    system_prompt: form.system_prompt,
    model_id: form.model_id || '',
  }
  try {
    if (editingId.value) {
      await apiPatch(`/chat-projects/${encodeURIComponent(editingId.value)}`, payload)
      ui.notify('项目已保存')
    } else {
      await apiPost('/chat-projects', payload)
      ui.notify('项目已创建')
    }
    dialog.value = false
    await load()
  } catch (err) {
    formError.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

function openChat(project: Project, sessionId?: string) {
  managerDialog.value = false
  const query: Record<string, string> = { project: project.id }
  if (sessionId) query.session = sessionId
  router.push({ path: '/chat', query })
}

async function openWorkspace(project: Project) {
  activeProject.value = project
  managerTab.value = 'files'
  managerDialog.value = true
  currentFilePath.value = ''
  fileEntries.value = []
  filesError.value = ''
  await Promise.all([loadFiles(''), loadProjectSessions(project.id)])
}

async function loadFiles(path: string) {
  if (!activeProject.value) return
  filesError.value = ''
  try {
    const res = await apiGet<{ path: string; entries: FileEntry[] }>(
      `/chat-projects/${encodeURIComponent(activeProject.value.id)}/files`,
      { path },
    )
    currentFilePath.value = res.path || ''
    fileEntries.value = res.entries || []
  } catch (err) {
    filesError.value = err instanceof Error ? err.message : String(err)
    fileEntries.value = []
  }
}

function onFileClick(entry: FileEntry) {
  if (entry.is_dir) {
    void loadFiles(entry.path)
  } else {
    void previewFile(entry)
  }
}

function navigateUp() {
  if (!currentFilePath.value) return
  const parts = currentFilePath.value.split('/')
  parts.pop()
  void loadFiles(parts.join('/'))
}

async function previewFile(entry: FileEntry) {
  if (!activeProject.value) return
  try {
    const res = await apiGet<{ path: string; kind: string; content: string }>(
      `/chat-projects/${encodeURIComponent(activeProject.value.id)}/file`,
      { path: entry.path },
    )
    previewPath.value = res.path || entry.path
    previewKind.value = res.kind
    previewContent.value = res.content || ''
    previewDialog.value = true
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

function downloadUrl(path: string): string {
  const projectId = activeProject.value?.id || ''
  return `/api/v1/chat-projects/${encodeURIComponent(projectId)}/download?path=${encodeURIComponent(path)}`
}

async function loadProjectSessions(projectId: string) {
  try {
    projectSessions.value = await apiGet<Session[]>(
      `/chat-projects/${encodeURIComponent(projectId)}/sessions`,
    )
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function createProjectSession() {
  if (!activeProject.value) return
  try {
    const session = await apiPost<Session>(
      `/chat-projects/${encodeURIComponent(activeProject.value.id)}/sessions`,
    )
    managerDialog.value = false
    router.push({ path: '/chat', query: { project: activeProject.value.id, session: session.id } })
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function removeProject() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await apiDelete(`/chat-projects/${encodeURIComponent(deleteTarget.value.id)}`)
    ui.notify('项目已删除')
    deleteTarget.value = null
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deleting.value = false
  }
}

onMounted(async () => {
  await Promise.all([load(), loadModels()])
})
</script>

<style scoped>
.project-card {
  height: 100%;
  display: flex;
  flex-direction: column;
}
.project-icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 11px;
  background: var(--alice-soft);
  flex-shrink: 0;
}
.project-name {
  font-size: 15px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.project-desc {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 38px;
}
.project-path {
  display: flex;
  align-items: center;
  padding: 7px 10px;
  border-radius: 9px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: var(--alice-muted);
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.project-workspace-files,
.project-session-list {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
}
.project-file-list {
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  overflow: hidden;
}
.project-file-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-bottom: 1px solid var(--alice-border);
}
.project-file-row:last-child { border-bottom: none; }
.project-file-main {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
  text-align: left;
  padding: 2px 0;
}
.project-file-name {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.project-session-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--alice-border);
}
.project-session-row:last-child { border-bottom: none; }
.project-preview-text {
  max-height: 60vh;
  overflow: auto;
  font-size: 12.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--alice-font-mono);
}
.project-preview-image {
  display: block;
  max-width: 100%;
  max-height: 65vh;
  margin: 0 auto;
  border-radius: 10px;
}
</style>
