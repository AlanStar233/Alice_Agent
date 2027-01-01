<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">Skills</h2>
        <div class="page-subtitle">
          启动只注入名称/描述/路径，命中后模型通过 read_skill 工具按需读取完整 SKILL.md
        </div>
      </div>
      <div class="d-flex ga-2 align-center">
        <v-btn variant="tonal" prepend-icon="mdi-folder-cog-outline" @click="openSettings">
          目录设置
        </v-btn>
        <v-btn color="primary" variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          重新扫描
        </v-btn>
      </div>
    </div>

    <div class="dashboard-pill-row">
      <div class="dashboard-pill">
        <v-icon size="16" color="primary">mdi-lightning-bolt-outline</v-icon>
        <span>已发现 Skills <strong>{{ skills.length }}</strong></span>
      </div>
      <div class="dashboard-pill">
        <v-icon size="16" :color="skillsEnabled ? 'success' : 'default'">mdi-toggle-switch-outline</v-icon>
        <span>状态 <strong>{{ skillsEnabled ? '已启用' : '已禁用' }}</strong></span>
      </div>
      <div class="dashboard-pill">
        <v-icon size="16" color="secondary">mdi-folder-outline</v-icon>
        <span>扫描目录 <strong>{{ directories.length }}</strong></span>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <div class="d-flex ga-3 align-center mb-4">
      <v-text-field
        v-model="search"
        placeholder="搜索 Skill 名称、描述或路径"
        prepend-inner-icon="mdi-magnify"
        hide-details
        clearable
        density="comfortable"
        style="max-width: 360px"
      />
      <v-spacer />
      <span class="text-caption muted">显示 {{ filteredSkills.length }} / {{ skills.length }}</span>
    </div>

    <v-skeleton-loader v-if="loading" type="card" />

    <div v-else-if="!skills.length" class="section-card skills-empty">
      <div class="skills-empty-icon">
        <v-icon size="28" color="primary">mdi-lightning-bolt-outline</v-icon>
      </div>
      <div class="text-h6 font-weight-semibold mt-3">未发现 SKILL.md</div>
      <div class="page-subtitle mt-1" style="text-align: center">
        在配置的 Skills 目录下创建 <span class="mono">&lt;skill-name&gt;/SKILL.md</span>，或调整扫描目录
      </div>
      <div class="d-flex ga-2 mt-4">
        <v-btn variant="tonal" prepend-icon="mdi-folder-cog-outline" @click="openSettings">
          目录设置
        </v-btn>
        <v-btn color="primary" prepend-icon="mdi-refresh" :loading="loading" @click="load">重新扫描</v-btn>
      </div>
      <div v-if="directories.length" class="skills-dirs-preview mt-4">
        <span class="text-caption muted">当前扫描目录：</span>
        <v-chip v-for="dir in directories" :key="dir" size="x-small" variant="tonal" class="mr-1 mt-1">
          {{ dir }}
        </v-chip>
      </div>
    </div>

    <div v-else-if="!filteredSkills.length" class="section-card skills-empty">
      <v-icon size="32" color="medium-emphasis">mdi-magnify-close</v-icon>
      <div class="text-body-2 muted mt-3">没有匹配 “{{ search }}” 的 Skill</div>
    </div>

    <div v-else class="skills-grid">
      <v-card
        v-for="skill in filteredSkills"
        :key="skill.name"
        class="section-card skill-card"
        @click="openSkill(skill)"
      >
        <div class="skill-card-head">
          <div class="skill-icon">
            <v-icon size="20">mdi-lightning-bolt-outline</v-icon>
          </div>
          <div style="min-width: 0">
            <div class="skill-name mono">{{ skill.name }}</div>
            <div class="skill-desc">{{ skill.description || '（无描述，建议在 SKILL.md frontmatter 中补充 description）' }}</div>
          </div>
        </div>
        <div class="skill-path mono" :title="skill.path">
          <v-icon size="13" class="mr-1">mdi-file-document-outline</v-icon>{{ skill.path }}
        </div>
        <div class="skill-card-footer">
          <span class="text-caption muted">SKILL.md</span>
          <v-spacer />
          <v-btn
            size="small"
            variant="tonal"
            color="primary"
            prepend-icon="mdi-eye-outline"
            @click.stop="openSkill(skill)"
          >
            查看内容
          </v-btn>
        </div>
      </v-card>
    </div>

    <v-dialog v-model="dialog" max-width="920">
      <v-card class="pa-6 d-flex flex-column" style="max-height: 88vh">
        <div class="d-flex justify-space-between align-start gap-3 mb-3">
          <div class="d-flex align-center gap-3" style="min-width: 0">
            <div class="skill-icon">
              <v-icon size="20">mdi-lightning-bolt-outline</v-icon>
            </div>
            <div style="min-width: 0">
              <div class="text-h6 font-weight-semibold mono">{{ detail?.name }}</div>
              <div class="field-hint">{{ detail?.description || '（无描述）' }}</div>
            </div>
          </div>
          <v-btn icon variant="text" size="small" @click="dialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>

        <div class="skill-detail-path mono mb-3">
          <v-icon size="13" class="mr-1">mdi-file-document-outline</v-icon>{{ detail?.path }}
        </div>

        <div v-if="detail?.files?.length" class="skill-files-bar mb-3">
          <span class="text-caption muted mr-2">配套文件</span>
          <v-chip
            v-for="file in detail.files"
            :key="file.path"
            size="x-small"
            :variant="activeFile === file.path ? 'flat' : 'tonal'"
            :color="activeFile === file.path ? 'primary' : undefined"
            class="mr-1 mt-1"
            @click="openSkillFile(file)"
          >
            {{ file.path }}
            <span v-if="!file.is_entry" class="ml-1 skill-file-size">
              {{ formatFileSize(file.size) }}
            </span>
          </v-chip>
        </div>

        <div class="d-flex align-center ga-2 mb-3">
          <v-btn-toggle v-model="viewMode" density="compact" variant="outlined" divided>
            <v-btn value="preview" size="small" prepend-icon="mdi-eye-outline">Markdown 预览</v-btn>
            <v-btn value="raw" size="small" prepend-icon="mdi-code-braces">原文</v-btn>
          </v-btn-toggle>
          <span v-if="activeFile !== 'SKILL.md'" class="text-caption muted mono">{{ activeFile }}</span>
          <v-spacer />
          <v-btn
            v-if="activeFile !== 'SKILL.md'"
            size="x-small"
            variant="text"
            @click="openSkillFile({ path: 'SKILL.md', size: 0, is_entry: true })"
          >
            返回 SKILL.md
          </v-btn>
          <span class="text-caption muted">{{ currentContent.length }} 字符</span>
        </div>

        <div class="skill-detail-body">
          <div v-if="fileLoading" class="text-center py-6 muted">加载文件内容…</div>
          <div v-else-if="viewMode === 'preview'" class="markdown-body" v-html="renderedContent" />
          <pre v-else class="skill-raw">{{ currentContent }}</pre>
        </div>
      </v-card>
    </v-dialog>

    <!-- Skills 目录设置 -->
    <v-dialog v-model="settingsDialog" max-width="720">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-3">
          <div>
            <div class="text-h6 font-weight-semibold">Skills 目录设置</div>
            <div class="field-hint">设置启用状态与扫描目录；可通过文件夹选择器直接浏览选择</div>
          </div>
          <v-btn icon variant="text" size="small" @click="settingsDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>

        <v-alert v-if="settingsError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ settingsError }}
        </v-alert>

        <div class="settings-row">
          <div class="property-info">
            <div class="property-name">启用 Skills</div>
            <div class="property-hint">关闭后不再向模型注入 Skills 名称/描述，read_skill 工具仍可用但通常不需要</div>
          </div>
          <v-switch v-model="settings.enabled" hide-details />
        </div>

        <div class="settings-row settings-row--block">
          <div class="d-flex justify-space-between align-center mb-2">
            <div class="property-info" style="padding-right: 0">
              <div class="property-name">扫描目录</div>
              <div class="property-hint">
                递归扫描目录下的 SKILL.md；点击「从浏览器选择文件夹」会读取浏览器所选文件夹并导入到 data/skills/&lt;文件夹名&gt; 后自动加入扫描目录
              </div>
            </div>
            <v-btn
              size="small"
              color="primary"
              variant="tonal"
              prepend-icon="mdi-folder-upload-outline"
              :loading="folderImporting"
              @click="importFolderFromBrowser"
            >
              从浏览器选择文件夹
            </v-btn>
          </div>

          <div v-if="settings.directories.length" class="settings-dir-list">
            <div v-for="(dir, idx) in settings.directories" :key="dir" class="settings-dir-row">
              <div class="folder-icon-small">
                <v-icon size="16" color="primary">mdi-folder-outline</v-icon>
              </div>
              <span class="mono settings-dir-path" :title="dir">{{ dir }}</span>
              <v-btn
                size="x-small"
                variant="text"
                color="error"
                icon="mdi-delete-outline"
                title="移除目录"
                @click="removeDirectory(idx)"
              />
            </div>
          </div>
          <div v-else class="text-caption muted py-2">还没有配置扫描目录</div>

          <div class="d-flex flex-wrap ga-2 mt-3">
            <v-chip
              v-for="preset in defaultDirs"
              :key="preset"
              size="x-small"
              variant="tonal"
              class="shortcut-chip"
              @click="addPresetDir(preset)"
            >
              <v-icon size="12" start>mdi-plus</v-icon>{{ preset }}
            </v-chip>
          </div>
        </div>

        <div class="d-flex justify-end ga-2 mt-5">
          <v-btn variant="text" @click="settingsDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="savingSettings" @click="saveSettings">保存目录设置</v-btn>
        </div>
      </v-card>
    </v-dialog>

  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiGet, apiPost, apiPut } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { pickFolderFromBrowser } from '@/utils/browserFolder'
import { renderMarkdown } from '@/utils/markdown'

interface SkillItem {
  name: string
  description: string
  path: string
}

interface SkillFile {
  path: string
  size: number
  is_entry?: boolean
}

interface SkillDetail extends SkillItem {
  content: string
  files?: SkillFile[]
}

const ui = useUiStore()
const skills = ref<SkillItem[]>([])
const loading = ref(true)
const error = ref('')
const search = ref('')
const skillsEnabled = ref(true)
const directories = ref<string[]>([])

const settingsDialog = ref(false)
const savingSettings = ref(false)
const settingsError = ref('')
const settings = reactive<{ enabled: boolean; directories: string[] }>({
  enabled: true,
  directories: [],
})
const folderImporting = ref(false)
const defaultDirs = ['.alice/skills', 'skills', '~/.alice/skills']

const dialog = ref(false)
const detail = ref<SkillDetail | null>(null)
const viewMode = ref<'preview' | 'raw'>('preview')
const activeFile = ref('SKILL.md')
const fileContent = ref('')
const fileLoading = ref(false)

const currentContent = computed(() =>
  activeFile.value === 'SKILL.md' ? detail.value?.content || '' : fileContent.value,
)

const filteredSkills = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return skills.value
  return skills.value.filter((s) =>
    `${s.name} ${s.description} ${s.path}`.toLowerCase().includes(q),
  )
})

const renderedContent = computed(() => renderMarkdown(stripFrontmatter(currentContent.value)))

function formatFileSize(size: number): string {
  if (!size) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

async function openSkillFile(file: SkillFile) {
  if (!detail.value) return
  if (file.is_entry || file.path === 'SKILL.md') {
    activeFile.value = 'SKILL.md'
    fileContent.value = ''
    return
  }
  fileLoading.value = true
  try {
    const res = await apiGet<{ content: string }>(
      `/skills/${encodeURIComponent(detail.value.name)}/file?path=${encodeURIComponent(file.path)}`,
    )
    activeFile.value = file.path
    fileContent.value = res.content || ''
    viewMode.value = 'raw'
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    fileLoading.value = false
  }
}

function stripFrontmatter(text: string): string {
  if (!text.startsWith('---')) return text
  const end = text.indexOf('\n---', 3)
  if (end === -1) return text
  return text.slice(end + 4).replace(/^\s+/, '')
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [skillRes, configRes] = await Promise.all([
      apiGet<SkillItem[]>('/skills'),
      apiGet<{ values: { enabled?: boolean; directories?: string[] } }>('/config/skills'),
    ])
    skills.value = skillRes
    skillsEnabled.value = configRes.values?.enabled !== false
    directories.value = configRes.values?.directories || []
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function openSettings() {
  settingsError.value = ''
  try {
    const res = await apiGet<{ values: { enabled?: boolean; directories?: string[] } }>(
      '/config/skills',
    )
    settings.enabled = res.values?.enabled !== false
    settings.directories = [...(res.values?.directories || [])]
    settingsDialog.value = true
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

async function importFolderFromBrowser() {
  folderImporting.value = true
  settingsError.value = ''
  try {
    const picked = await pickFolderFromBrowser()
    if (!picked) return
    const res = await apiPost<{
      folder_name: string
      path: string
      files: number
      directories: string[]
    }>('/skills/import-folder', picked)
    settings.directories = [...(res.directories || settings.directories)]
    if (!settings.directories.includes(res.path)) settings.directories.push(res.path)
    ui.notify(`已导入文件夹 ${picked.folder_name}（${res.files} 个文件）`)
    await load()
  } catch (err) {
    settingsError.value = err instanceof Error ? err.message : String(err)
  } finally {
    folderImporting.value = false
  }
}

function removeDirectory(idx: number) {
  settings.directories.splice(idx, 1)
}

function addPresetDir(dir: string) {
  if (!settings.directories.includes(dir)) settings.directories.push(dir)
}

async function saveSettings() {
  savingSettings.value = true
  settingsError.value = ''
  try {
    await apiPut('/config/skills', {
      enabled: settings.enabled,
      directories: settings.directories.map((d) => d.trim()).filter(Boolean),
    })
    settingsDialog.value = false
    ui.notify('Skills 目录设置已保存')
    await load()
  } catch (err) {
    settingsError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingSettings.value = false
  }
}

async function openSkill(skill: SkillItem) {
  try {
    detail.value = await apiGet<SkillDetail>(`/skills/${encodeURIComponent(skill.name)}`)
    activeFile.value = 'SKILL.md'
    fileContent.value = ''
    viewMode.value = 'preview'
    dialog.value = true
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

onMounted(load)
</script>

<style scoped>
.dashboard-pill-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 20px;
}
.dashboard-pill-row strong {
  color: rgb(var(--v-theme-on-surface));
  font-weight: 600;
}
.skills-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 24px;
}
.skills-empty-icon {
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border-radius: 16px;
  background: var(--alice-soft);
}
.skills-dirs-preview {
  text-align: center;
}
.skills-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 18px;
}
.skill-card {
  display: flex;
  flex-direction: column;
  margin-bottom: 0 !important;
  padding: 18px 20px 12px;
  cursor: pointer;
  transition: border-color 0.18s ease, background-color 0.18s ease;
}
.skill-card:hover {
  border-color: rgba(var(--v-theme-primary), 0.45) !important;
  background: rgba(var(--v-theme-primary), 0.025) !important;
}
.skill-card-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.skill-icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: var(--alice-soft);
  color: rgb(var(--v-theme-primary));
  flex-shrink: 0;
}
.skill-name {
  font-size: 0.98rem;
  font-weight: 600;
  line-height: 1.35;
  color: rgb(var(--v-theme-on-surface));
  word-break: break-word;
}
.skill-desc {
  margin-top: 4px;
  color: var(--alice-muted);
  font-size: 0.82rem;
  line-height: 1.55;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.skill-path {
  display: flex;
  align-items: center;
  margin-top: 14px;
  padding: 7px 10px;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: var(--alice-subtle);
  font-size: 11.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.skill-card-footer {
  display: flex;
  align-items: center;
  margin-top: 12px;
  padding-top: 9px;
  border-top: 1px solid var(--alice-border);
}
.skill-files-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  padding: 8px 10px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.035);
}
.skill-file-size {
  opacity: 0.72;
  font-size: 10px;
}
.skill-detail-path {
  display: flex;
  align-items: center;
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: var(--alice-muted);
  font-size: 12px;
  word-break: break-all;
}
.skill-detail-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  border: 1px solid var(--alice-border);
  border-radius: 16px;
  padding: 16px 18px;
  background: rgb(var(--v-theme-surface));
}
.skill-raw {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--alice-font-mono);
}
@media (max-width: 960px) {
  .skills-grid {
    grid-template-columns: 1fr;
  }
}
.settings-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 14px 0;
  border-bottom: 1px solid var(--alice-border);
}
.settings-row:last-of-type {
  border-bottom: 0;
}
.settings-row--block {
  flex-direction: column;
  align-items: stretch;
  gap: 8px;
}
.settings-row .property-name {
  font-size: 0.88rem;
  font-weight: 600;
  color: rgb(var(--v-theme-on-surface));
}
.settings-row .property-hint {
  margin-top: 4px;
  color: var(--alice-muted);
  font-size: 0.78rem;
  line-height: 1.5;
}
.settings-row .property-info {
  flex: 1;
  min-width: 0;
}
.settings-dir-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.settings-dir-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--alice-border);
  border-radius: 12px;
}
.folder-icon-small {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: var(--alice-soft);
  flex-shrink: 0;
}
.settings-dir-path {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.shortcut-chip {
  cursor: pointer;
}
</style>
