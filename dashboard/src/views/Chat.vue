<template>
  <div class="live-chat-page">
    <aside class="live-chat-sidebar">
      <div class="live-chat-sidebar-head">
        <div>
          <div class="text-subtitle-2 font-weight-semibold">实时聊天</div>
          <div class="text-caption muted">Web 会话</div>
        </div>
        <v-btn
          color="primary"
          size="small"
          variant="tonal"
          prepend-icon="mdi-plus"
          @click="newChat"
        >
          新对话
        </v-btn>
      </div>
      <div class="live-chat-connection">
        <span class="live-chat-dot" :class="{ 'is-online': connected }" />
        <span class="text-caption muted">{{ connected ? '连接已就绪' : '连接中…' }}</span>
      </div>
      <div class="live-chat-search">
        <v-text-field
          v-model="sessionSearch"
          placeholder="搜索会话 / 消息内容"
          prepend-inner-icon="mdi-magnify"
          density="compact"
          variant="outlined"
          hide-details
          clearable
          @update:model-value="onSearchChange"
        />
      </div>
      <div class="live-chat-session-list">
        <button
          v-for="session in webSessions"
          :key="session.id"
          type="button"
          class="live-chat-session-item"
          :class="{ 'is-active': selectedSessionId === session.id }"
          @click="openSession(session.id)"
        >
          <div class="live-chat-session-title">
            {{ session.alias || session.title || session.display_name || session.id }}
          </div>
          <div class="live-chat-session-meta">
            <span v-if="session.project_id" class="live-chat-project-tag">
              {{ projectName(session.project_id) }}
            </span>
            <span v-else>未归属项目</span>
            <span>·</span>
            <span>{{ formatDateTime(session.updated_at) }}</span>
          </div>
        </button>
        <div v-if="!webSessions.length" class="live-chat-sidebar-empty">
          还没有 Web 会话，点击「新对话」开始
        </div>
      </div>
    </aside>

    <section class="live-chat-main">
      <div class="live-chat-toolbar">
        <div class="d-flex align-center ga-2" style="min-width: 0">
          <div class="live-chat-avatar">
            <v-icon size="18" color="white">mdi-robot-happy-outline</v-icon>
          </div>
          <div style="min-width: 0">
            <div class="live-chat-title">
              {{ currentSession?.alias || currentSession?.title || '新对话' }}
            </div>
            <div class="text-caption muted mono live-chat-sub">
              {{ selectedSessionId || '尚未创建会话' }}
            </div>
          </div>
        </div>
        <div class="d-flex align-center ga-2 flex-wrap live-chat-toolbar-actions">
          <v-select
            v-model="selectedAgentId"
            :items="agentItems"
            item-title="name"
            item-value="id"
            :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
            density="compact"
            variant="outlined"
            hide-details
            label="Agent"
            style="width: 210px"
            :disabled="streamingActive"
            @update:model-value="onAgentChange"
          >
            <template #item="{ props, item }">
              <v-list-item
                v-bind="props"
                :title="item.raw.name"
                :subtitle="item.raw.description || item.raw.model_id || item.raw.id"
              />
            </template>
          </v-select>
          <v-select
            v-model="selectedProjectId"
            :items="projectItems"
            :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
            density="compact"
            variant="outlined"
            hide-details
            label="项目"
            style="width: 200px"
            :disabled="streamingActive"
          />
          <v-btn
            variant="tonal"
            size="small"
            prepend-icon="mdi-folder-plus-outline"
            :disabled="streamingActive"
            @click="openQuickProject"
          >
            新建项目
          </v-btn>
          <v-btn
            :variant="ttsEnabled ? 'flat' : 'tonal'"
            :color="ttsEnabled ? 'primary' : undefined"
            size="small"
            icon
            :title="ttsEnabled ? '关闭自动朗读' : '开启自动朗读'"
            @click="toggleTts"
          >
            <v-icon size="18">{{ ttsEnabled ? 'mdi-volume-high' : 'mdi-volume-off' }}</v-icon>
          </v-btn>
          <v-btn
            variant="tonal"
            size="small"
            prepend-icon="mdi-refresh"
            :loading="loadingMessages"
            @click="reloadCurrent"
          >
            刷新
          </v-btn>
        </div>
      </div>

      <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-2">
        {{ error }}
      </v-alert>

      <div ref="scrollEl" class="live-chat-messages">
        <div v-if="!messages.length && !streamingActive" class="live-chat-empty">
          <div class="live-chat-empty-icon">
            <v-icon size="30" color="primary">mdi-chat-processing-outline</v-icon>
          </div>
          <div class="text-h6 font-weight-semibold mt-3">开始和 Alice 对话</div>
          <div class="text-caption muted mt-1">
            支持流式回复、工具调用、项目工作区和会话历史
          </div>
        </div>

        <div v-for="msg in messages" :key="msg.id" class="live-msg-row" :class="msg.role">
          <div v-if="msg.role === 'assistant'" class="live-msg-avatar">
            <v-icon size="16" color="white">mdi-robot-happy-outline</v-icon>
          </div>
          <div class="live-msg-bubble" :class="msg.role">
            <div v-if="msg.meta?.images?.length" class="live-msg-images">
              <img
                v-for="(img, idx) in msg.meta.images"
                :key="idx"
                :src="imageSrc(img)"
                class="live-msg-image"
                alt="图片"
                loading="lazy"
              />
            </div>
            <div
              v-if="msg.role === 'assistant'"
              class="markdown-body"
              v-html="renderMarkdown(msg.content || '')"
            />
            <div v-else class="live-msg-plain">{{ msg.content }}</div>
            <div v-if="msg.meta?.files?.length" class="live-msg-files">
              <div v-for="(file, idx) in msg.meta.files" :key="idx" class="live-msg-file-wrap">
                <a
                  class="live-msg-file"
                  :href="file.url || '#'"
                  target="_blank"
                  rel="noreferrer"
                >
                  <v-icon size="14">mdi-paperclip</v-icon>
                  {{ file.name || '附件' }}
                </a>
                <v-btn
                  v-if="file.url"
                  icon
                  size="x-small"
                  variant="text"
                  title="预览附件"
                  @click="openPreview(file)"
                >
                  <v-icon size="14">mdi-eye-outline</v-icon>
                </v-btn>
              </div>
            </div>
            <div v-if="msg.meta?.cards?.length" class="text-caption muted mt-1">
              包含一张模板卡片
            </div>
            <div v-if="msg.role === 'user' && msg.content" class="live-msg-actions live-msg-actions--user">
              <v-btn
                size="x-small"
                variant="text"
                prepend-icon="mdi-pencil-outline"
                :disabled="streamingActive"
                @click="openEditMessage(msg)"
              >
                编辑重发
              </v-btn>
            </div>
            <div v-if="msg.role === 'assistant' && msg.content" class="live-msg-actions">
              <v-btn
                size="x-small"
                variant="text"
                prepend-icon="mdi-volume-high"
                @click="speak(msg.content)"
              >
                朗读
              </v-btn>
              <v-btn
                size="x-small"
                variant="text"
                prepend-icon="mdi-refresh"
                :disabled="streamingActive"
                @click="regenerate(msg)"
              >
                重新生成
              </v-btn>
            </div>
          </div>
        </div>

        <div v-if="streamingActive || progressText" class="live-msg-row assistant">
          <div class="live-msg-avatar">
            <v-icon size="16" color="white">mdi-robot-happy-outline</v-icon>
          </div>
          <div class="live-msg-bubble assistant">
            <div v-if="progressText" class="live-progress">
              <span class="live-progress-dot" />
              {{ progressText }}
            </div>
            <div v-if="streamingText" class="markdown-body" v-html="renderMarkdown(streamingText)" />
            <div v-else-if="streamingActive && !progressText" class="live-typing">
              <span />
              <span />
              <span />
            </div>
          </div>
        </div>
      </div>

      <div v-if="pendingAttachments.length" class="live-chat-attachments">
        <div v-for="att in pendingAttachments" :key="att.id" class="attachment-chip">
          <img
            v-if="att.kind === 'image'"
            :src="att.dataUrl"
            class="attachment-thumb"
            :alt="att.name"
          />
          <v-icon v-else size="15">mdi-file-outline</v-icon>
          <span class="attachment-name" :title="att.name">{{ att.name }}</span>
          <v-btn
            icon
            size="x-small"
            variant="text"
            title="移除附件"
            @click="removeAttachment(att.id)"
          >
            <v-icon size="14">mdi-close</v-icon>
          </v-btn>
        </div>
      </div>
      <div class="live-chat-composer">
        <input
          ref="fileInput"
          type="file"
          class="live-chat-file-input"
          multiple
          accept="image/*,.txt,.md,.markdown,.json,.csv,.tsv,.yaml,.yml,.log,.pdf,.doc,.docx,.xls,.xlsx,.zip,.mp3,.m4a,.wav,.mp4"
          @change="onFilesPicked"
        />
        <v-btn
          icon
          variant="tonal"
          height="44"
          width="44"
          title="添加图片或文件"
          :disabled="streamingActive"
          @click="fileInput?.click()"
        >
          <v-icon size="20">mdi-paperclip</v-icon>
        </v-btn>
        <v-btn
          icon
          :variant="listening ? 'flat' : 'tonal'"
          :color="listening ? 'error' : undefined"
          height="44"
          width="44"
          :title="listening ? '停止语音输入' : '语音输入'"
          :disabled="streamingActive"
          @click="toggleSpeechInput"
        >
          <v-icon size="20">{{ listening ? 'mdi-microphone-off' : 'mdi-microphone-outline' }}</v-icon>
        </v-btn>
        <v-btn
          icon
          variant="tonal"
          height="44"
          width="44"
          :title="hasImageModel ? '生成图片（使用图像生成模型）' : '生成图片（请先在模型与供应商添加图像生成模型）'"
          :disabled="streamingActive"
          @click="sendImagePrompt"
        >
          <v-icon size="20" :color="hasImageModel ? 'primary' : undefined">mdi-image-outline</v-icon>
        </v-btn>
        <v-textarea
          v-model="inputText"
          variant="outlined"
          density="comfortable"
          hide-details
          auto-grow
          max-rows="6"
          rows="1"
          placeholder="输入消息，Enter 发送，Shift+Enter 换行"
          :disabled="streamingActive"
          @keydown.enter.exact.prevent="send"
        />
        <v-btn
          v-if="streamingActive"
          color="warning"
          variant="tonal"
          height="44"
          prepend-icon="mdi-stop"
          @click="cancel"
        >
          停止
        </v-btn>
        <v-btn
          v-else
          color="primary"
          height="44"
          prepend-icon="mdi-send"
          :disabled="(!inputText.trim() && !pendingAttachments.length) || !connected"
          @click="send"
        >
          发送
        </v-btn>
      </div>
    </section>

    <v-dialog v-model="editDialog" max-width="640">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">编辑消息并重发</div>
            <div class="text-caption muted">将作为新的用户消息发送</div>
          </div>
          <v-btn icon variant="text" size="small" @click="editDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-textarea
          v-model="editText"
          variant="outlined"
          density="comfortable"
          rows="4"
          auto-grow
          hide-details
          class="mb-4"
        />
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="editDialog = false">取消</v-btn>
          <v-btn color="primary" :disabled="!editText.trim()" @click="saveEditMessage">
            保存并重发
          </v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="previewDialog" max-width="920">
      <v-card class="pa-4">
        <div class="d-flex justify-space-between align-center mb-3">
          <div class="font-weight-medium">{{ previewFile?.name || '附件预览' }}</div>
          <v-btn icon variant="text" size="small" @click="previewDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <img
          v-if="previewIsImage"
          :src="previewFile?.url"
          class="preview-image"
          alt="附件预览"
        />
        <iframe
          v-else
          :src="previewFile?.url"
          class="preview-frame"
          title="附件预览"
        />
      </v-card>
    </v-dialog>

    <v-dialog v-model="quickProjectDialog" max-width="620">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6">快速创建项目</div>
            <div class="text-caption muted">创建后自动切换到该项目开始新对话</div>
          </div>
          <v-btn icon variant="text" size="small" @click="quickProjectDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="quickProjectError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ quickProjectError }}
        </v-alert>
        <v-text-field
          v-model="quickProjectForm.name"
          label="项目名称"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />
        <v-text-field
          v-model="quickProjectForm.description"
          label="项目描述（可选）"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />
        <v-text-field
          v-model="quickProjectForm.workspace_dir"
          label="工作目录（可选，相对工作区根目录或绝对路径）"
          variant="outlined"
          density="comfortable"
          hide-details
          placeholder="workspace/project"
          class="mb-3"
        />
        <v-select
          v-model="quickProjectForm.model_id"
          :items="modelItems"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          label="默认模型（可选，留空跟随全局）"
          variant="outlined"
          density="comfortable"
          hide-details
          clearable
          class="mb-3"
        />
        <v-textarea
          v-model="quickProjectForm.system_prompt"
          label="项目指令（可选）"
          variant="outlined"
          density="comfortable"
          hide-details
          rows="3"
          auto-grow
          class="mb-4"
        />
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="quickProjectDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="creatingProject" @click="createQuickProject">
            创建并开始聊天
          </v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { apiGet, apiPost } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { renderMarkdown } from '@/utils/markdown'
import { formatDateTime } from '@/utils/time'

interface Project {
  id: string
  name: string
}
interface AgentOption {
  id: string
  name: string
  description?: string
  model_id?: string
  is_default?: boolean
  enabled?: boolean
}
interface Session {
  id: string
  umo: string
  title?: string
  alias?: string
  display_name?: string
  project_id?: string
  platform?: string
  updated_at?: number
}
interface Message {
  id: number | string
  role: string
  content: string
  trace_id?: string
  meta?: Record<string, any>
}

interface PendingAttachment {
  id: string
  name: string
  mime_type: string
  kind: 'image' | 'file'
  base64: string
  dataUrl: string
  size: number
}

const route = useRouteSafe()
const ui = useUiStore()

const projects = ref<Project[]>([])
const sessions = ref<Session[]>([])
const agents = ref<AgentOption[]>([])
const selectedAgentId = ref(localStorage.getItem('alice_agent:live_chat_agent') || 'default')
const selectedProjectId = ref('')
const selectedSessionId = ref('')
const messages = ref<Message[]>([])
const inputText = ref('')
const sessionSearch = ref('')
const editDialog = ref(false)
const editText = ref('')
const previewDialog = ref(false)
const previewFile = ref<Record<string, any> | null>(null)
const listening = ref(false)
const pendingAttachments = ref<PendingAttachment[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const TTS_KEY = 'alice_agent:live_chat_tts'
const ttsEnabled = ref(
  typeof localStorage !== 'undefined' && localStorage.getItem(TTS_KEY) === '1',
)
const connected = ref(false)
const streamingActive = ref(false)
const streamingText = ref('')
const progressText = ref('')
const loadingMessages = ref(false)
const error = ref('')
const scrollEl = ref<HTMLElement | null>(null)
const quickProjectDialog = ref(false)
const creatingProject = ref(false)
const quickProjectError = ref('')
const quickProjectForm = reactive({
  name: '',
  description: '',
  workspace_dir: '',
  system_prompt: '',
  model_id: '',
})
const modelItems = ref<Array<{ title: string; value: string }>>([])
const hasImageModel = ref(false)
let ws: WebSocket | null = null
let destroyed = false
let reconnectTimer: number | undefined
let searchTimer: number | undefined
let recognition: any = null

function useRouteSafe() {
  return useRoute()
}

const webSessions = computed(() =>
  sessions.value.filter((session) => session.platform === 'webchat'),
)
const currentSession = computed(() =>
  sessions.value.find((session) => session.id === selectedSessionId.value),
)
const projectItems = computed(() => [
  { title: '不指定项目', value: '' },
  ...projects.value.map((item) => ({ title: item.name, value: item.id })),
])
const agentItems = computed(() =>
  agents.value.filter((agent) => agent.enabled !== false || agent.id === selectedAgentId.value),
)
const previewIsImage = computed(() => {
  const file = previewFile.value
  if (!file?.url) return false
  const url = String(file.url)
  return (
    url.startsWith('data:image') ||
    /\.(png|jpe?g|gif|webp|bmp|svg)(\?|$)/i.test(url) ||
    /\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(String(file.name || ''))
  )
})

function projectName(projectId: string): string {
  return projects.value.find((item) => item.id === projectId)?.name || projectId
}

function imageSrc(img: any): string {
  if (!img) return ''
  if (img.url) return img.url
  if (img.base64) {
    if (String(img.base64).startsWith('data:')) return img.base64
    return `data:${img.mime_type || 'image/png'};base64,${img.base64}`
  }
  if (img.file) return `/api/v1/media/incoming/${encodeURIComponent(String(img.file).split('/').pop() || '')}`
  return ''
}

function scrollToBottom() {
  void nextTick(() => {
    if (scrollEl.value) scrollEl.value.scrollTop = scrollEl.value.scrollHeight
  })
}

async function loadProjects() {
  try {
    projects.value = await apiGet<Project[]>('/chat-projects')
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function loadAgents() {
  try {
    agents.value = await apiGet<AgentOption[]>('/chat/agents')
    if (!agents.value.some((agent) => agent.id === selectedAgentId.value)) {
      selectedAgentId.value = agents.value[0]?.id || 'default'
    }
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

function onAgentChange(value: string) {
  selectedAgentId.value = value || 'default'
  localStorage.setItem('alice_agent:live_chat_agent', selectedAgentId.value)
}

async function loadModels() {
  try {
    const res = await apiGet<{
      models: Array<{ id: string; model_type?: string; enable?: boolean }>
    }>('/providers')
    modelItems.value = (res.models || [])
      .filter((model) => (model.model_type || 'chat') === 'chat' && model.enable !== false)
      .map((model) => ({ title: model.id, value: model.id }))
    hasImageModel.value = (res.models || []).some(
      (model) => model.model_type === 'image' && model.enable !== false,
    )
  } catch {
    modelItems.value = []
    hasImageModel.value = false
  }
}

async function loadSessions() {
  try {
    const q = sessionSearch.value.trim()
    sessions.value = await apiGet<Session[]>('/sessions', q ? { q } : undefined)
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

function onSearchChange() {
  if (searchTimer) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    searchTimer = undefined
    void loadSessions()
  }, 250)
}

function openEditMessage(msg: Message) {
  if (streamingActive.value) {
    ui.notify('当前回复尚未结束，请先停止', 'warning')
    return
  }
  editText.value = String(msg.content || '')
  editDialog.value = true
}

function saveEditMessage() {
  const text = editText.value.trim()
  if (!text) return
  editDialog.value = false
  sendText(text)
}

function regenerate(msg: Message) {
  if (streamingActive.value) {
    ui.notify('当前回复尚未结束，请先停止', 'warning')
    return
  }
  const idx = messages.value.findIndex((item) => item.id === msg.id)
  if (idx < 0) return
  for (let i = idx - 1; i >= 0; i -= 1) {
    const item = messages.value[i]
    if (item.role === 'user' && String(item.content || '').trim()) {
      sendText(String(item.content).trim())
      return
    }
  }
  ui.notify('没有找到对应的用户消息', 'warning')
}

function openPreview(file: Record<string, any>) {
  if (!file?.url) return
  previewFile.value = file
  previewDialog.value = true
}

function toggleSpeechInput() {
  const SpeechRecognitionApi =
    (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
  if (!SpeechRecognitionApi) {
    ui.notify('当前浏览器不支持语音识别，请使用 Chrome / Edge 或手动输入', 'warning')
    return
  }
  if (listening.value) {
    try {
      recognition?.stop()
    } catch {
      // ignore
    }
    listening.value = false
    return
  }
  try {
    recognition = new SpeechRecognitionApi()
    recognition.lang = 'zh-CN'
    recognition.interimResults = true
    recognition.continuous = false
    recognition.onresult = (event: any) => {
      let transcript = ''
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        transcript += String(event.results[i][0]?.transcript || '')
      }
      if (transcript) {
        const base = inputText.value.trim()
        inputText.value = base ? `${base} ${transcript}` : transcript
      }
    }
    recognition.onend = () => {
      listening.value = false
    }
    recognition.onerror = (event: any) => {
      listening.value = false
      ui.notify(`语音识别失败：${event?.error || '未知错误'}`, 'error')
    }
    recognition.start()
    listening.value = true
  } catch (err) {
    listening.value = false
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

function sendText(text: string) {
  if (streamingActive.value) return
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    ui.notify('实时连接尚未就绪，请稍后重试', 'warning')
    return
  }
  messages.value.push({
    id: `local-${Date.now()}`,
    role: 'user',
    content: text,
    meta: {},
  })
  scrollToBottom()
  ws.send(
    JSON.stringify({
      type: 'chat',
      message: text,
      session_id: selectedSessionId.value || undefined,
      project_id: selectedProjectId.value || undefined,
      agent_id: selectedAgentId.value || 'default',
    }),
  )
}

async function loadMessages(sessionId: string) {
  if (!sessionId) {
    messages.value = []
    return
  }
  loadingMessages.value = true
  error.value = ''
  try {
    const res = await apiGet<{ session: Session; messages: Message[] }>(
      `/sessions/${encodeURIComponent(sessionId)}/messages`,
    )
    selectedProjectId.value = res.session.project_id || ''
    messages.value = (res.messages || []).filter((msg) => {
      if (msg.role === 'user') return true
      if (msg.role !== 'assistant') return false
      const hasText = String(msg.content || '').trim().length > 0
      const meta = msg.meta || {}
      const hasAttachments =
        Boolean(meta.images?.length) ||
        Boolean(meta.files?.length) ||
        Boolean(meta.cards?.length)
      // Intermediate tool-call steps are persisted as empty assistant messages.
      return hasText || hasAttachments
    })
    scrollToBottom()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loadingMessages.value = false
  }
}

async function openSession(sessionId: string) {
  if (streamingActive.value) {
    ui.notify('当前回复尚未结束，请先停止', 'warning')
    return
  }
  selectedSessionId.value = sessionId
  await loadMessages(sessionId)
}

function openQuickProject() {
  quickProjectForm.name = ''
  quickProjectForm.description = ''
  quickProjectForm.workspace_dir = ''
  quickProjectForm.system_prompt = ''
  quickProjectForm.model_id = ''
  quickProjectError.value = ''
  quickProjectDialog.value = true
}

async function createQuickProject() {
  if (!quickProjectForm.name.trim()) {
    quickProjectError.value = '请填写项目名称'
    return
  }
  creatingProject.value = true
  quickProjectError.value = ''
  try {
    const created = await apiPost<Project>('/chat-projects', {
      name: quickProjectForm.name.trim(),
      description: quickProjectForm.description,
      workspace_dir: quickProjectForm.workspace_dir,
      system_prompt: quickProjectForm.system_prompt,
      model_id: quickProjectForm.model_id || '',
    })
    quickProjectDialog.value = false
    await loadProjects()
    if (selectedSessionId.value || messages.value.length) {
      selectedSessionId.value = ''
      messages.value = []
    }
    selectedProjectId.value = created.id
    ui.notify(`项目「${created.name}」已创建`)
  } catch (err) {
    quickProjectError.value = err instanceof Error ? err.message : String(err)
  } finally {
    creatingProject.value = false
  }
}

function newChat() {
  if (streamingActive.value) {
    ui.notify('当前回复尚未结束，请先停止', 'warning')
    return
  }
  selectedSessionId.value = ''
  messages.value = []
  streamingText.value = ''
  progressText.value = ''
  error.value = ''
}

async function reloadCurrent() {
  await Promise.all([loadSessions(), loadProjects()])
  if (selectedSessionId.value) await loadMessages(selectedSessionId.value)
}

function connect() {
  if (destroyed) return
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
  ws = new WebSocket(`${proto}://${window.location.host}/api/v1/live-chat/ws`)
  ws.onopen = () => {
    connected.value = true
  }
  ws.onclose = () => {
    connected.value = false
    if (!destroyed) {
      reconnectTimer = window.setTimeout(connect, 2000)
    }
  }
  ws.onerror = () => {
    connected.value = false
  }
  ws.onmessage = (event) => {
    try {
      handleWsEvent(JSON.parse(event.data))
    } catch (err) {
      console.error('Invalid live chat event', err)
    }
  }
}

function handleWsEvent(event: any) {
  const type = String(event?.type || '')
  if (type === 'ready') {
    connected.value = true
  } else if (type === 'pong') {
    return
  } else if (type === 'start') {
    if (event.session_id) selectedSessionId.value = String(event.session_id)
    streamingActive.value = true
    streamingText.value = ''
    progressText.value = ''
    error.value = ''
    scrollToBottom()
  } else if (type === 'delta') {
    progressText.value = ''
    streamingText.value += String(event.text || '')
    scrollToBottom()
  } else if (type === 'reasoning') {
    if (!progressText.value) progressText.value = '正在思考…'
  } else if (type === 'progress') {
    progressText.value = String(event.text || '')
  } else if (type === 'tool') {
    const data = event.data || {}
    progressText.value =
      event.status === 'started' ? `正在调用工具：${data.name || ''}` : ''
  } else if (type === 'error') {
    progressText.value = ''
    streamingActive.value = false
    streamingText.value = ''
    messages.value = messages.value.filter((msg) => !String(msg.id).startsWith('local-'))
    if (selectedSessionId.value) void loadMessages(selectedSessionId.value)
    ui.notify(String(event.message || '请求失败'), 'error')
  } else if (type === 'cancelled') {
    stopSpeaking()
    streamingActive.value = false
    streamingText.value = ''
    progressText.value = ''
    void loadMessages(selectedSessionId.value)
    void loadSessions()
  } else if (type === 'session_title') {
    const sid = String(event.session_id || '')
    const title = String(event.title || '')
    if (sid && title) {
      const target = sessions.value.find((session) => session.id === sid)
      if (target) target.title = title
      else void loadSessions()
    }
  } else if (type === 'done') {
    streamingActive.value = false
    progressText.value = ''
    streamingText.value = ''
    if (event.session_id) selectedSessionId.value = String(event.session_id)
    if (ttsEnabled.value && event.text) speak(String(event.text))
    void loadMessages(selectedSessionId.value)
    void loadSessions()
  }
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(reader.error || new Error('文件读取失败'))
    reader.readAsDataURL(file)
  })
}

async function onFilesPicked(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  for (const file of files) {
    if (pendingAttachments.value.length >= 10) {
      ui.notify('一次最多添加 10 个附件', 'warning')
      break
    }
    if (file.size > 20_000_000) {
      ui.notify(`附件过大（最多 20MB）：${file.name}`, 'error')
      continue
    }
    try {
      const dataUrl = await readFileAsDataUrl(file)
      const base64 = dataUrl.split(',', 2)[1] || ''
      const kind: 'image' | 'file' = file.type.startsWith('image/') ? 'image' : 'file'
      pendingAttachments.value.push({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        name: file.name || (kind === 'image' ? '图片' : '附件'),
        mime_type: file.type || (kind === 'image' ? 'image/png' : 'application/octet-stream'),
        kind,
        base64,
        dataUrl,
        size: file.size,
      })
    } catch (err) {
      ui.notify(err instanceof Error ? err.message : String(err), 'error')
    }
  }
  input.value = ''
}

function removeAttachment(id: string) {
  pendingAttachments.value = pendingAttachments.value.filter((item) => item.id !== id)
}

function stripMarkdownForSpeech(text: string) {
  return String(text || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_`~|\-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function speak(text: string) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
    ui.notify('当前浏览器不支持语音朗读', 'warning')
    return
  }
  const content = stripMarkdownForSpeech(text)
  if (!content) return
  const synth = window.speechSynthesis
  synth.cancel()
  const utterance = new SpeechSynthesisUtterance(content)
  utterance.lang = 'zh-CN'
  const voices = synth.getVoices()
  const zhVoice = voices.find((voice) => String(voice.lang || '').toLowerCase().startsWith('zh'))
  if (zhVoice) utterance.voice = zhVoice
  synth.speak(utterance)
}

function stopSpeaking() {
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    window.speechSynthesis.cancel()
  }
}

function toggleTts() {
  ttsEnabled.value = !ttsEnabled.value
  localStorage.setItem(TTS_KEY, ttsEnabled.value ? '1' : '0')
  if (!ttsEnabled.value) stopSpeaking()
  ui.notify(ttsEnabled.value ? '已开启自动朗读' : '已关闭自动朗读')
}

function send() {
  const text = inputText.value.trim()
  if ((!text && !pendingAttachments.value.length) || streamingActive.value) return
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    ui.notify('实时连接尚未就绪，请稍后重试', 'warning')
    return
  }
  const attachments = pendingAttachments.value.map((att) => ({
    kind: att.kind,
    name: att.name,
    mime_type: att.mime_type,
    data: att.base64,
  }))
  const meta: Record<string, any> = {}
  const images = pendingAttachments.value
    .filter((att) => att.kind === 'image')
    .map((att) => ({ file: '', mime_type: att.mime_type, url: att.dataUrl }))
  const files = pendingAttachments.value
    .filter((att) => att.kind !== 'image')
    .map((att) => ({ name: att.name, file: '', url: att.dataUrl }))
  if (images.length) meta.images = images
  if (files.length) meta.files = files
  const displayText =
    text || (images.length ? '[图片]' : files.length ? '[文件]' : '')
  messages.value.push({
    id: `local-${Date.now()}`,
    role: 'user',
    content: displayText,
    meta,
  })
  inputText.value = ''
  pendingAttachments.value = []
  scrollToBottom()
  ws.send(
    JSON.stringify({
      type: 'chat',
      message: text,
      session_id: selectedSessionId.value || undefined,
      project_id: selectedProjectId.value || undefined,
      agent_id: selectedAgentId.value || 'default',
      attachments: attachments.length ? attachments : undefined,
    }),
  )
}

function sendImagePrompt() {
  if (streamingActive.value) {
    ui.notify('当前回复尚未结束，请先停止', 'warning')
    return
  }
  if (!hasImageModel.value) {
    ui.notify('请先在「模型与供应商」添加并启用模型类型为「图像生成」的模型', 'warning')
    return
  }
  const prompt = inputText.value.trim()
  if (!prompt) {
    ui.notify('请先输入图片描述', 'warning')
    return
  }
  inputText.value = ''
  sendText(`请使用 generate_image 工具生成图片：${prompt}`)
}

function cancel() {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'cancel' }))
  }
}

onMounted(async () => {
  connect()
  await Promise.all([loadProjects(), loadSessions(), loadAgents(), loadModels()])
  if (route.query.project) selectedProjectId.value = String(route.query.project)
  if (route.query.session) await openSession(String(route.query.session))
})

onUnmounted(() => {
  destroyed = true
  stopSpeaking()
  if (searchTimer) window.clearTimeout(searchTimer)
  try {
    recognition?.stop()
  } catch {
    // ignore
  }
  if (reconnectTimer) window.clearTimeout(reconnectTimer)
  if (ws) {
    ws.onclose = null
    ws.close()
  }
})
</script>

<style scoped>
.live-chat-page {
  display: grid;
  grid-template-columns: 270px minmax(0, 1fr);
  gap: 18px;
  height: calc(100dvh - var(--alice-toolbar-height) - 64px);
  min-height: 520px;
}
.live-chat-sidebar {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border: 1px solid var(--alice-border);
  border-radius: 18px;
  background: rgb(var(--v-theme-surface));
  overflow: hidden;
}
.live-chat-sidebar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 14px 10px;
}
.live-chat-connection {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0 16px 10px;
  border-bottom: 1px solid var(--alice-border);
}
.live-chat-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: rgba(var(--v-theme-on-surface), 0.3);
}
.live-chat-dot.is-online {
  background: rgb(var(--v-theme-success));
  box-shadow: 0 0 0 3px rgba(var(--v-theme-success), 0.15);
}
.live-chat-search {
  padding: 0 12px 10px;
  border-bottom: 1px solid var(--alice-border);
}
.live-chat-session-list {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
  padding: 8px;
}
.live-chat-session-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: 10px 11px;
  border: 0;
  border-radius: 11px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  transition: background 0.15s ease;
}
.live-chat-session-item:hover {
  background: rgba(var(--v-theme-primary), 0.06);
}
.live-chat-session-item.is-active {
  background: rgba(var(--v-theme-primary), 0.12);
}
.live-chat-session-title {
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.live-chat-session-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 4px;
  font-size: 11px;
  color: var(--alice-muted);
}
.live-chat-project-tag {
  color: rgb(var(--v-theme-primary));
}
.live-chat-sidebar-empty {
  padding: 26px 12px;
  text-align: center;
  font-size: 12px;
  color: var(--alice-muted);
  line-height: 1.6;
}
.live-chat-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  border: 1px solid var(--alice-border);
  border-radius: 18px;
  background: rgb(var(--v-theme-surface));
  overflow: hidden;
}
.live-chat-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--alice-border);
}
.live-chat-avatar,
.live-msg-avatar {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  background: linear-gradient(135deg, rgb(var(--v-theme-primary)), #5e7ce2);
  flex-shrink: 0;
}
.live-chat-title {
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.live-chat-sub {
  font-size: 10.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.live-chat-messages {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  background: rgba(var(--v-theme-on-surface), 0.015);
}
.live-chat-empty {
  margin: auto;
  text-align: center;
  padding: 30px;
}
.live-chat-empty-icon {
  display: grid;
  place-items: center;
  width: 62px;
  height: 62px;
  margin: 0 auto;
  border-radius: 18px;
  background: var(--alice-soft);
}
.live-msg-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  max-width: 88%;
}
.live-msg-row.user {
  align-self: flex-end;
  flex-direction: row-reverse;
}
.live-msg-row.assistant {
  align-self: flex-start;
}
.live-msg-bubble {
  min-width: 0;
  padding: 10px 13px;
  border-radius: 15px;
  font-size: 13.5px;
  line-height: 1.65;
  word-break: break-word;
}
.live-msg-bubble.user {
  background: rgb(var(--v-theme-primary));
  color: white;
  border-top-right-radius: 4px;
}
.live-msg-bubble.assistant {
  background: rgba(var(--v-theme-on-surface), 0.045);
  border: 1px solid var(--alice-border);
  border-top-left-radius: 4px;
}
.live-msg-plain {
  white-space: pre-wrap;
}
.live-msg-images {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.live-msg-image {
  max-width: 220px;
  max-height: 180px;
  border-radius: 10px;
  object-fit: cover;
}
.live-msg-files {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.live-msg-file-wrap {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  border-radius: 10px;
  background: rgba(var(--v-theme-primary), 0.08);
}
.live-msg-file {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  color: rgb(var(--v-theme-primary));
  font-size: 12px;
  text-decoration: none;
}
.live-msg-actions--user {
  color: rgba(255, 255, 255, 0.85);
}
.preview-image {
  display: block;
  max-width: 100%;
  max-height: 75vh;
  margin: 0 auto;
  border-radius: 10px;
}
.preview-frame {
  width: 100%;
  height: 75vh;
  border: 1px solid var(--alice-border);
  border-radius: 10px;
  background: white;
}
.live-progress {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 6px;
  font-size: 12px;
  color: var(--alice-muted, var(--alice-muted));
}
.live-progress-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: rgb(var(--v-theme-primary));
  animation: pulse 1.2s ease-in-out infinite;
}
.live-typing {
  display: inline-flex;
  gap: 4px;
  padding: 3px 0;
}
.live-typing span {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: rgba(var(--v-theme-on-surface), 0.35);
  animation: typing 1.2s infinite ease-in-out;
}
.live-typing span:nth-child(2) {
  animation-delay: 0.15s;
}
.live-typing span:nth-child(3) {
  animation-delay: 0.3s;
}
.live-chat-composer {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  padding: 12px 14px;
  border-top: 1px solid var(--alice-border);
  background: rgb(var(--v-theme-surface));
}
.live-chat-file-input {
  display: none;
}
.live-chat-attachments {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px 0;
  background: rgb(var(--v-theme-surface));
}
.attachment-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 260px;
  padding: 4px 6px 4px 8px;
  border: 1px solid var(--alice-border);
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.03);
  font-size: 12px;
}
.attachment-thumb {
  width: 26px;
  height: 26px;
  border-radius: 6px;
  object-fit: cover;
}
.attachment-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.live-msg-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 2px;
  margin-bottom: -4px;
  opacity: 0.65;
}
.live-msg-actions:hover {
  opacity: 1;
}
@keyframes typing {
  0%, 60%, 100% { opacity: 0.35; transform: translateY(0); }
  30% { opacity: 1; transform: translateY(-2px); }
}
@keyframes pulse {
  0%, 100% { opacity: 0.5; }
  50% { opacity: 1; }
}
@media (max-width: 960px) {
  .live-chat-page {
    grid-template-columns: 1fr;
    height: auto;
  }
  .live-chat-sidebar {
    max-height: 220px;
  }
  .live-chat-main {
    min-height: 65vh;
  }
}
</style>
