<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">插件</h2>
        <div class="page-subtitle">
          本地插件目录：data/plugins/&lt;id&gt;/plugin.json + plugin.py；支持工具、指令、Prompt 模板与工具 hook
        </div>
      </div>
      <div class="d-flex ga-2 flex-wrap">
        <input
          ref="zipInput"
          type="file"
          accept=".zip,application/zip"
          class="hidden-file-input"
          @change="onZipPicked"
        />
        <input
          ref="folderInput"
          type="file"
          webkitdirectory
          multiple
          class="hidden-file-input"
          @change="onFolderPicked"
        />
        <v-btn variant="tonal" prepend-icon="mdi-folder-upload-outline" :loading="uploading" @click="folderInput?.click()">
          上传插件文件夹
        </v-btn>
        <v-btn variant="tonal" prepend-icon="mdi-upload-outline" :loading="uploading" @click="zipInput?.click()">
          上传插件 ZIP
        </v-btn>
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="reloadPlugins">
          重新加载
        </v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>
    <v-alert v-if="message" type="success" variant="tonal" density="compact" class="mb-4">
      {{ message }}
    </v-alert>

    <div v-if="!plugins.length" class="plugins-empty section-card">
      <v-icon size="40" color="medium-emphasis">mdi-puzzle-outline</v-icon>
      <div class="font-weight-medium mt-3">还没有本地插件</div>
      <div class="text-caption muted mt-1">
        在 data/plugins 下创建插件目录后点击「重新加载」
      </div>
    </div>
    <div v-else class="plugins-grid">
      <div v-for="plugin in plugins" :key="plugin.id" class="plugin-card">
        <div class="plugin-head">
          <div style="min-width: 0">
            <div class="d-flex align-center ga-2 flex-wrap">
              <span class="plugin-name">{{ plugin.name }}</span>
              <v-chip size="x-small" variant="tonal">v{{ plugin.version }}</v-chip>
              <v-chip
                size="x-small"
                variant="tonal"
                :color="plugin.enabled ? (plugin.loaded ? 'success' : 'error') : 'default'"
              >
                {{ plugin.enabled ? (plugin.loaded ? '已加载' : '加载失败') : '已禁用' }}
              </v-chip>
            </div>
            <div class="plugin-id mono">{{ plugin.id }}</div>
          </div>
          <v-switch
            :model-value="plugin.enabled"
            color="primary"
            hide-details
            density="compact"
            @update:model-value="(val) => togglePlugin(plugin, Boolean(val))"
          />
        </div>
        <div class="plugin-desc">{{ plugin.description || '（无描述）' }}</div>
        <v-alert v-if="plugin.error" type="error" variant="tonal" density="compact">
          {{ plugin.error }}
        </v-alert>
        <div class="plugin-meta">
          <span>工具 {{ plugin.tools?.length || 0 }}</span>
          <span>指令 {{ plugin.commands?.length || 0 }}</span>
        </div>
        <div v-if="plugin.tools?.length || plugin.commands?.length" class="plugin-items">
          <v-chip v-for="name in plugin.tools || []" :key="`t-${name}`" size="x-small" variant="tonal">
            工具 · {{ name }}
          </v-chip>
          <v-chip
            v-for="name in plugin.commands || []"
            :key="`c-${name}`"
            size="x-small"
            variant="tonal"
            color="primary"
          >
            /{{ name }}
          </v-chip>
        </div>
        <div class="plugin-footer">
          <v-btn
            v-if="plugin.config_schema?.length"
            size="small"
            variant="tonal"
            prepend-icon="mdi-cog-outline"
            @click="openConfig(plugin)"
          >
            配置
          </v-btn>
        </div>
      </div>
    </div>

    <v-dialog v-model="uploadDialog" max-width="700">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">安装插件 · {{ uploadPreview?.manifest?.name }}</div>
            <div class="field-hint">已解析插件清单，确认后将安装到 data/plugins/ 并立即加载</div>
          </div>
          <v-btn icon variant="text" size="small" @click="uploadDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="uploadError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ uploadError }}
        </v-alert>
        <template v-if="uploadPreview">
          <div class="parse-grid">
            <div class="parse-item"><span class="muted">插件 ID</span><span class="mono">{{ uploadPreview.manifest.id }}</span></div>
            <div class="parse-item"><span class="muted">名称</span><span>{{ uploadPreview.manifest.name }}</span></div>
            <div class="parse-item"><span class="muted">版本</span><span>v{{ uploadPreview.manifest.version }}</span></div>
            <div class="parse-item"><span class="muted">入口</span><span class="mono">{{ uploadPreview.manifest.entry }}</span></div>
            <div class="parse-item"><span class="muted">文件数</span><span>{{ uploadPreview.file_count }} 个 · {{ formatBytes(uploadPreview.total_bytes) }}</span></div>
            <div class="parse-item"><span class="muted">来源</span><span>{{ uploadPreview.source_format === 'zip' ? 'ZIP 压缩包' : '本地文件夹' }}</span></div>
          </div>
          <div class="parse-desc">{{ uploadPreview.manifest.description || '（无描述）' }}</div>
          <template v-if="uploadPreview.manifest.config_schema?.length">
            <div class="parse-section-title">配置项（{{ uploadPreview.manifest.config_schema.length }}）</div>
            <div class="parse-config-list">
              <div
                v-for="field in uploadPreview.manifest.config_schema"
                :key="field.key"
                class="parse-config-row"
              >
                <span class="mono">{{ field.key }}</span>
                <span class="muted">{{ field.type || 'string' }} · {{ field.label || field.key }}</span>
              </div>
            </div>
          </template>
          <div class="parse-section-title">文件预览</div>
          <div class="parse-file-list mono">
            <div v-for="path in uploadPreview.files.slice(0, 60)" :key="path">{{ path }}</div>
            <div v-if="uploadPreview.files.length > 60" class="muted">
              … 还有 {{ uploadPreview.files.length - 60 }} 个文件
            </div>
          </div>
        </template>
        <div class="d-flex justify-end ga-2 mt-5">
          <v-btn variant="text" :disabled="installingPlugin" @click="uploadDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="installingPlugin" @click="confirmInstallPlugin">
            确认安装并加载
          </v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="configDialog" max-width="640">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">插件配置 · {{ editingPlugin?.name }}</div>
            <div class="field-hint">保存后会自动重新加载全部插件</div>
          </div>
          <v-btn icon variant="text" size="small" @click="configDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="configError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ configError }}
        </v-alert>
        <div class="config-form">
          <SchemaForm v-if="editingPlugin" v-model="configValues" :fields="configFields" />
        </div>
        <div class="d-flex justify-end ga-2 mt-4">
          <v-btn variant="text" @click="configDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="savingConfig" @click="saveConfig">保存</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiGet, apiPost, apiPut, http } from '@/api/client'
import SchemaForm from '@/components/schema-form/SchemaForm.vue'
import { useUiStore } from '@/stores/ui'

interface PluginRow {
  id: string
  name: string
  version: string
  description: string
  enabled: boolean
  loaded: boolean
  error: string
  config: Record<string, any>
  config_schema: any[]
  tools: string[]
  commands: string[]
}

const ui = useUiStore()
const plugins = ref<PluginRow[]>([])
const loading = ref(false)
const error = ref('')
const message = ref('')
const configDialog = ref(false)
const editingPlugin = ref<PluginRow | null>(null)
const configValues = ref<Record<string, any>>({})
const configError = ref('')
const savingConfig = ref(false)
const zipInput = ref<HTMLInputElement | null>(null)
const folderInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const uploadDialog = ref(false)
const uploadPreview = ref<any>(null)
const uploadError = ref('')
const uploadingSource = ref<'zip' | 'folder'>('zip')
const pendingZipBuffer = ref<ArrayBuffer | null>(null)
const pendingFolderPayload = ref<Record<string, any> | null>(null)
const installingPlugin = ref(false)

const configFields = computed(() => {
  const schema = editingPlugin.value?.config_schema || []
  return schema.map((field) => ({
    ...field,
    type: field.type === 'secret' ? 'secret' : field.type || 'string',
    label: field.label || field.key,
  }))
})

function formatBytes(bytes?: number) {
  const value = Number(bytes || 0)
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / 1024 / 1024).toFixed(2)} MB`
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = String(reader.result || '')
      resolve(result.includes(',') ? result.split(',', 2)[1] : result)
    }
    reader.onerror = () => reject(reader.error || new Error('读取文件失败'))
    reader.readAsDataURL(file)
  })
}

async function onZipPicked(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  uploading.value = true
  uploadError.value = ''
  try {
    const buffer = await file.arrayBuffer()
    const preview = (await http.post('/plugins/parse-zip', buffer, {
      headers: { 'Content-Type': 'application/zip' },
      timeout: 60000,
    })) as unknown as Record<string, any>
    pendingZipBuffer.value = buffer
    pendingFolderPayload.value = null
    uploadingSource.value = 'zip'
    uploadPreview.value = preview
    uploadDialog.value = true
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    uploading.value = false
  }
}

async function onFolderPicked(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return
  uploading.value = true
  uploadError.value = ''
  try {
    const firstPath = (files[0] as any).webkitRelativePath || files[0].name
    const folderName = String(firstPath).split('/')[0] || 'plugin'
    const payloadFiles = []
    let total = 0
    for (const file of files) {
      const rel = String((file as any).webkitRelativePath || file.name)
      total += file.size
      if (total > 20 * 1024 * 1024) throw new Error('插件文件夹内容过大（最多 20MB）')
      payloadFiles.push({ path: rel, content_base64: await fileToBase64(file) })
    }
    const payload = { folder_name: folderName, files: payloadFiles }
    const preview = (await http.post('/plugins/parse-folder', payload, { timeout: 60000 })) as unknown as Record<string, any>
    pendingZipBuffer.value = null
    pendingFolderPayload.value = payload
    uploadingSource.value = 'folder'
    uploadPreview.value = preview
    uploadDialog.value = true
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    uploading.value = false
  }
}

async function confirmInstallPlugin() {
  installingPlugin.value = true
  uploadError.value = ''
  try {
    if (uploadingSource.value === 'zip' && pendingZipBuffer.value) {
      await http.post('/plugins/import-zip', pendingZipBuffer.value, {
        headers: { 'Content-Type': 'application/zip' },
        timeout: 60000,
      })
    } else if (uploadingSource.value === 'folder' && pendingFolderPayload.value) {
      await http.post('/plugins/import-folder', pendingFolderPayload.value, { timeout: 60000 })
    }
    uploadDialog.value = false
    ui.notify('插件已安装并加载')
    await load()
  } catch (err) {
    uploadError.value = err instanceof Error ? err.message : String(err)
  } finally {
    installingPlugin.value = false
  }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    plugins.value = await apiGet<PluginRow[]>('/plugins')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function reloadPlugins() {
  loading.value = true
  error.value = ''
  try {
    plugins.value = await apiPost<PluginRow[]>('/plugins/reload')
    message.value = '插件已重新加载'
    ui.notify('插件已重新加载')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function togglePlugin(plugin: PluginRow, enabled: boolean) {
  try {
    await apiPost(`/plugins/${encodeURIComponent(plugin.id)}/enable`, { enabled })
    ui.notify(enabled ? `已启用插件 ${plugin.name}` : `已禁用插件 ${plugin.name}`)
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

function openConfig(plugin: PluginRow) {
  editingPlugin.value = plugin
  configValues.value = { ...(plugin.config || {}) }
  configError.value = ''
  configDialog.value = true
}

async function saveConfig() {
  if (!editingPlugin.value) return
  savingConfig.value = true
  configError.value = ''
  try {
    await apiPut(`/plugins/${encodeURIComponent(editingPlugin.value.id)}/config`, configValues.value)
    configDialog.value = false
    ui.notify('插件配置已保存')
    await load()
  } catch (err) {
    configError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingConfig.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.plugins-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 60px 20px;
}
.plugins-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 12px;
}
.plugin-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.plugin-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
}
.plugin-name {
  font-weight: 600;
  font-size: 14px;
}
.plugin-id {
  color: var(--alice-subtle);
  color: var(--alice-subtle);
  font-size: 10px;
  margin-top: 2px;
}
.plugin-desc {
  font-size: 12px;
  color: rgba(var(--v-theme-on-surface), 0.8);
  line-height: 1.5;
}
.plugin-meta {
  display: flex;
  gap: 12px;
  color: var(--alice-subtle);
  font-size: 11px;
}
.plugin-items {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.plugin-footer {
  display: flex;
  justify-content: flex-end;
  padding-top: 2px;
}
.hidden-file-input {
  display: none;
}
.parse-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-bottom: 10px;
}
.parse-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 7px 10px;
  border: 1px solid var(--alice-border);
  border-radius: 10px;
  font-size: 11.5px;
}
.parse-desc {
  margin-bottom: 10px;
  color: rgba(var(--v-theme-on-surface), 0.82);
  font-size: 12px;
  line-height: 1.5;
}
.parse-section-title {
  margin: 10px 0 6px;
  font-size: 11.5px;
  font-weight: 600;
}
.parse-config-list,
.parse-file-list {
  border: 1px solid var(--alice-border);
  border-radius: 10px;
  overflow: hidden;
  max-height: 140px;
  overflow-y: auto;
}
.parse-config-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 5px 10px;
  border-bottom: 1px solid var(--alice-border);
  font-size: 11px;
}
.parse-config-row:last-child,
.parse-file-list > div:last-child {
  border-bottom: 0;
}
.parse-file-list {
  padding: 5px 10px;
  font-size: 10.5px;
  line-height: 1.7;
  color: var(--alice-subtle);
}
</style>
