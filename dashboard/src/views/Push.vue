<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">主动推送</h2>
        <div class="page-subtitle">
          向指定会话主动发送文本、Markdown 富文本或模板卡片，可附带图片
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>
    <v-alert v-if="result" type="success" variant="tonal" density="compact" class="mb-4">
      推送成功 · 目标 <span class="mono">{{ result.target_umo }}</span> · trace
      <span class="mono">{{ result.trace_id }}</span>
    </v-alert>

    <div class="push-layout">
      <div class="push-editor-card">
        <div class="push-field">
          <div class="push-label">目标会话</div>
          <v-combobox
            v-model="form.target_umo"
            class="push-target-combobox"
            :items="targets"
            item-title="title"
            item-value="value"
            :return-object="false"
            variant="outlined"
            density="comfortable"
            hide-details
            placeholder="选择会话或输入 UMO"
            :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          >
            <template #item="{ props, item }">
              <v-list-item
                v-bind="props"
                :title="item.raw.title"
                :subtitle="item.raw.subtitle"
              />
            </template>
            <template #no-data>
              <v-list-item title="使用输入的 UMO" subtitle="格式：platform:adapter_id:type:session_id" />
            </template>
          </v-combobox>
        </div>

        <div class="push-field">
          <div class="push-label">消息类型</div>
          <div class="push-type-row">
            <button
              v-for="item in typeOptions"
              :key="item.value"
              type="button"
              class="push-type-btn"
              :class="{ 'is-active': form.msg_type === item.value }"
              @click="form.msg_type = item.value"
            >
              <v-icon size="17">{{ item.icon }}</v-icon>
              <span>{{ item.label }}</span>
            </button>
          </div>
        </div>

        <template v-if="form.msg_type !== 'card'">
          <div class="push-field">
            <div class="push-label">
              {{ form.msg_type === 'markdown' ? 'Markdown 内容' : '文本内容' }}
            </div>
            <v-textarea
              v-model="form.content"
              :rows="form.msg_type === 'markdown' ? 8 : 3"
              auto-grow
              variant="outlined"
              density="comfortable"
              hide-details
              :placeholder="
                form.msg_type === 'markdown'
                  ? '输入消息内容，支持 Markdown'
                  : '输入要推送的文本内容'
              "
              counter="20480"
            />
          </div>
          <div class="push-field">
            <div class="push-label">配图（可选，支持 URL 或本地上传）</div>
            <div class="image-input-row">
              <v-text-field
                v-model="form.image_url"
                variant="outlined"
                density="comfortable"
                hide-details
                clearable
                placeholder="输入图片 URL"
                prepend-inner-icon="mdi-image-outline"
              />
              <v-btn variant="tonal" prepend-icon="mdi-upload-outline" @click="pickTextImage">
                本地上传
              </v-btn>
              <input
                ref="textImageInput"
                type="file"
                accept="image/*"
                class="hidden-file-input"
                @change="onTextImagePicked"
              />
            </div>
            <div v-if="form.image_data" class="uploaded-file-chip">
              <v-chip size="small" closable @click:close="clearUploadedImage">
                <v-icon size="14" start>mdi-image-check-outline</v-icon>
                {{ form.image_name || '已上传本地图片' }}
              </v-chip>
            </div>
          </div>
        </template>

        <template v-else>
          <div class="push-form-grid">
            <div class="push-field">
              <div class="push-label">卡片类型</div>
              <v-select
                :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
                v-model="form.card_type"
                :items="cardTypeOptions"
                variant="outlined"
                density="comfortable"
                hide-details
              />
            </div>
            <div class="push-field">
              <div class="push-label">跳转链接（必填）</div>
              <v-text-field
                v-model="form.url"
                variant="outlined"
                density="comfortable"
                hide-details
                placeholder="输入链接 URL"
                prepend-inner-icon="mdi-link-variant"
              />
            </div>
          </div>
          <div class="push-field">
            <div class="push-label">卡片标题（必填）</div>
            <v-text-field
              v-model="form.title"
              variant="outlined"
              density="comfortable"
              hide-details
            />
          </div>
          <div class="push-form-grid">
            <div class="push-field">
              <div class="push-label">标题副文案</div>
              <v-text-field
                v-model="form.desc"
                variant="outlined"
                density="comfortable"
                hide-details
              />
            </div>
            <div class="push-field">
              <div class="push-label">
                封面图（URL 或本地上传）
                <span v-if="form.card_type === 'news_notice'" class="required-hint">必填</span>
              </div>
              <div class="image-input-row">
                <v-text-field
                  v-model="form.image_url"
                  variant="outlined"
                  density="comfortable"
                  hide-details
                  clearable
                  placeholder="输入图片 URL"
                  prepend-inner-icon="mdi-image-outline"
                />
                <v-btn variant="tonal" prepend-icon="mdi-upload-outline" @click="pickCardImage">
                  本地上传
                </v-btn>
                <input
                  ref="cardImageInput"
                  type="file"
                  accept="image/*"
                  class="hidden-file-input"
                  @change="onCardImagePicked"
                />
              </div>
              <div v-if="form.image_data" class="uploaded-file-chip">
                <v-chip size="small" closable @click:close="clearUploadedImage">
                  <v-icon size="14" start>mdi-image-check-outline</v-icon>
                  {{ form.image_name || '已上传本地图片' }}
                </v-chip>
              </div>
            </div>
          </div>
          <div class="push-field">
            <div class="push-label">正文内容</div>
            <v-textarea
              v-model="form.sub_title"
              rows="3"
              auto-grow
              variant="outlined"
              density="comfortable"
              hide-details
            />
          </div>
        </template>

        <div class="push-actions">
          <v-btn
            color="primary"
            size="large"
            prepend-icon="mdi-send-outline"
            :loading="sending"
            :disabled="!form.target_umo.trim()"
            @click="sendPush"
          >
            发送推送
          </v-btn>
        </div>
      </div>

      <div class="push-preview-card">
        <div class="push-preview-head">
          <span class="font-weight-semibold">效果预览</span>
          <span class="text-caption muted">企业微信展示样式</span>
        </div>
        <div class="push-preview-stage">
          <template v-if="form.msg_type !== 'card'">
            <div class="preview-bubble">
              <div
                v-if="form.msg_type === 'markdown'"
                class="preview-markdown markdown-body"
                v-html="renderMarkdown(form.content || '_（空内容）_')"
              />
              <div v-else class="preview-plain">{{ form.content || '（空内容）' }}</div>
              <img
                v-if="previewImageSrc"
                :src="previewImageSrc"
                class="preview-image"
                alt="配图预览"
              />
            </div>
          </template>
          <template v-else>
            <div class="preview-card">
              <img
                v-if="form.card_type === 'news_notice' && previewImageSrc"
                :src="previewImageSrc"
                class="preview-card-image"
                alt="卡片封面"
              />
              <div class="preview-card-body">
                <div class="preview-card-title">{{ form.title || '卡片标题' }}</div>
                <div v-if="form.desc.trim()" class="preview-card-desc">{{ form.desc }}</div>
                <div v-if="form.sub_title.trim()" class="preview-card-subtitle">
                  {{ form.sub_title }}
                </div>
                <div v-if="form.url.trim()" class="preview-card-link">
                  查看详情
                  <v-icon size="12">mdi-open-in-new</v-icon>
                </div>
              </div>
            </div>
          </template>
        </div>
        <div class="push-preview-tip">
          提示：企业微信主动消息中，文本与富文本统一以 Markdown 消息发送；模板卡片需要有效的 http(s) 跳转链接。本地上传的卡片封面会通过当前服务地址暴露，若企业微信无法访问，请在系统设置中配置「公网访问地址」。
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiGet, apiPost } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { renderMarkdown } from '@/utils/markdown'

interface PushTarget {
  value: string
  title: string
  subtitle?: string
}

interface PushResult {
  ok: boolean
  trace_id: string
  target_umo: string
  msg_type: string
}

const ui = useUiStore()
const targets = ref<PushTarget[]>([])
const loading = ref(false)
const sending = ref(false)
const error = ref('')
const result = ref<PushResult | null>(null)
const textImageInput = ref<HTMLInputElement | null>(null)
const cardImageInput = ref<HTMLInputElement | null>(null)

const typeOptions = [
  { value: 'text', label: '文本', icon: 'mdi-text' },
  { value: 'markdown', label: '富文本 Markdown', icon: 'mdi-format-text' },
  { value: 'card', label: '模板卡片', icon: 'mdi-card-text-outline' },
]
const cardTypeOptions = [
  { title: '图文模板卡片 news_notice', value: 'news_notice' },
  { title: '文本通知卡片 text_notice', value: 'text_notice' },
]

const form = reactive({
  target_umo: '',
  msg_type: 'markdown',
  content: '',
  image_url: '',
  image_data: '',
  image_name: '',
  card_type: 'news_notice',
  title: '',
  desc: '',
  sub_title: '',
  url: '',
})

const previewImageSrc = computed(() => form.image_data || form.image_url.trim())

function pickTextImage() {
  textImageInput.value?.click()
}

function pickCardImage() {
  cardImageInput.value?.click()
}

function readImageFile(file: File | undefined) {
  if (!file) return
  if (!file.type.startsWith('image/')) {
    ui.notify('只支持上传图片文件', 'error')
    return
  }
  if (file.size > 10 * 1024 * 1024) {
    ui.notify('图片过大（最多 10MB）', 'error')
    return
  }
  const reader = new FileReader()
  reader.onload = () => {
    form.image_data = String(reader.result || '')
    form.image_name = file.name
    form.image_url = ''
  }
  reader.onerror = () => ui.notify('读取图片失败', 'error')
  reader.readAsDataURL(file)
}

function onTextImagePicked(event: Event) {
  const input = event.target as HTMLInputElement
  readImageFile(input.files?.[0])
  input.value = ''
}

function onCardImagePicked(event: Event) {
  const input = event.target as HTMLInputElement
  readImageFile(input.files?.[0])
  input.value = ''
}

function clearUploadedImage() {
  form.image_data = ''
  form.image_name = ''
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    targets.value = await apiGet<PushTarget[]>('/push/targets')
    if (!form.target_umo && targets.value.length) {
      form.target_umo = targets.value[0].value
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function sendPush() {
  error.value = ''
  result.value = null
  if (!form.target_umo.trim()) {
    error.value = '请选择目标会话'
    return
  }
  sending.value = true
  try {
    const payload: Record<string, string> = {
      target_umo: form.target_umo.trim(),
      msg_type: form.msg_type,
      content: form.content,
      image_url: form.image_url.trim(),
      image_data: form.image_data,
      image_name: form.image_name,
      card_type: form.card_type,
      title: form.title,
      desc: form.desc,
      sub_title: form.sub_title,
      url: form.url,
    }
    result.value = await apiPost<PushResult>('/push', payload)
    ui.notify('主动推送已发送')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
    ui.notify(error.value, 'error')
  } finally {
    sending.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.push-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(320px, 420px);
  gap: 16px;
  align-items: start;
}
.push-editor-card,
.push-preview-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 18px 20px;
}
.push-editor-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.push-target-combobox {
  max-width: 520px;
}
.push-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.push-label {
  font-size: 12px;
  font-weight: 600;
  color: rgba(var(--v-theme-on-surface), 0.82);
}
.required-hint {
  margin-left: 4px;
  color: rgb(var(--v-theme-error));
  font-size: 10.5px;
  font-weight: 500;
}
.push-type-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.push-type-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  border-radius: 10px;
  border: 1px solid var(--alice-border);
  background: transparent;
  color: var(--alice-subtle);
  font-size: 12px;
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease, color 0.15s ease;
}
.push-type-btn:hover {
  border-color: rgba(var(--v-theme-primary), 0.35);
}
.push-type-btn.is-active {
  border-color: rgba(var(--v-theme-primary), 0.4);
  background: rgba(var(--v-theme-primary), 0.09);
  color: rgb(var(--v-theme-primary));
  font-weight: 600;
}
.push-form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.image-input-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.image-input-row :deep(.v-field) {
  flex: 1;
}
.hidden-file-input {
  display: none;
}
.uploaded-file-chip {
  margin-top: 6px;
}
.push-actions {
  display: flex;
  justify-content: flex-end;
  padding-top: 4px;
}
.push-preview-card {
  position: sticky;
  top: calc(var(--alice-toolbar-height) + 16px);
}
.push-preview-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}
.push-preview-stage {
  padding: 14px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.035);
  min-height: 120px;
}
.preview-bubble {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.preview-plain {
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
.preview-markdown {
  font-size: 13px;
  line-height: 1.6;
}
.preview-image {
  max-width: 100%;
  max-height: 220px;
  border-radius: 10px;
  border: 1px solid var(--alice-border);
  object-fit: contain;
  align-self: flex-start;
}
.preview-card {
  display: flex;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  background: rgb(var(--v-theme-surface));
}
.preview-card-image {
  width: 112px;
  height: 74px;
  object-fit: cover;
  border-radius: 8px;
  flex-shrink: 0;
  background: rgba(var(--v-theme-on-surface), 0.05);
}
.preview-card-body {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.preview-card-title {
  font-weight: 600;
  font-size: 13px;
  line-height: 1.35;
}
.preview-card-desc,
.preview-card-subtitle {
  color: var(--alice-subtle);
  font-size: 11.5px;
  line-height: 1.45;
  word-break: break-word;
}
.preview-card-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: rgb(var(--v-theme-primary));
  font-size: 11.5px;
  margin-top: 2px;
}
.push-preview-tip {
  margin-top: 12px;
  color: var(--alice-subtle);
  font-size: 10.5px;
  line-height: 1.5;
}
@media (max-width: 1100px) {
  .push-layout {
    grid-template-columns: 1fr;
  }
  .push-preview-card {
    position: static;
  }
  .push-form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
