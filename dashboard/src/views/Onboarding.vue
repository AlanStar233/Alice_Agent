<template>
  <v-main class="onboarding-page">
    <v-container class="onboarding-container" fluid>
      <div class="onboarding-brand">
        <div class="onboarding-logo">
          <img src="/favicon-256.png" alt="Alice Agent" />
        </div>
        <div>
          <h1>Alice Agent 初始化向导</h1>
          <p>只需几步完成最小可用配置，之后可随时在管理台调整</p>
        </div>
      </div>

      <div class="onboarding-steps">
        <div
          v-for="item in steps"
          :key="item.id"
          class="onboarding-step"
          :class="{ 'is-done': item.done, 'is-active': step === item.index }"
        >
          <span class="onboarding-step-num">
            <v-icon v-if="item.done" size="14">mdi-check</v-icon>
            <span v-else>{{ item.index }}</span>
          </span>
          <span>{{ item.label }}</span>
        </div>
      </div>

      <v-card class="onboarding-card pa-7">
        <v-alert
          v-if="error"
          type="error"
          variant="tonal"
          density="compact"
          class="mb-4"
        >
          {{ error }}
        </v-alert>
        <v-alert
          v-if="notice"
          type="info"
          variant="tonal"
          density="compact"
          class="mb-4"
        >
          {{ notice }}
        </v-alert>

        <!-- Step 1: admin account -->
        <template v-if="step === 1">
          <div class="onboarding-title">管理员账户</div>
          <div class="onboarding-desc">
            管理员密码已在登录页完成初始化。Alice Agent 采用单管理员模式，所有管理操作使用该账户登录。
          </div>
          <div class="onboarding-ready-box">
            <v-icon color="success" size="20">mdi-check-circle</v-icon>
            <span>管理员账户已就绪</span>
          </div>
          <div class="onboarding-actions">
            <v-btn color="primary" @click="step = 2">下一步：配置模型</v-btn>
          </div>
        </template>

        <!-- Step 2: model -->
        <template v-else-if="step === 2">
          <div class="onboarding-title">配置对话模型</div>
          <div class="onboarding-desc">
            配置一个 OpenAI-compatible 模型服务后，Web 实时聊天、企业微信机器人和 Agent 即可开始工作。
          </div>
          <v-alert
            v-if="modelReady"
            type="success"
            variant="tonal"
            density="compact"
            class="mb-4"
          >
            当前默认模型：<span class="mono">{{ status.providers.default_model }}</span>
          </v-alert>

          <div v-if="status.providers.available_models.length" class="onboarding-existing">
            <div class="onboarding-subtitle">使用已配置的模型</div>
            <div class="d-flex ga-2 align-center flex-wrap">
              <v-select
                v-model="existingModelId"
                :items="existingModelItems"
                item-title="title"
                item-value="value"
                :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
                label="选择已有对话模型"
                variant="outlined"
                density="comfortable"
                hide-details
                style="min-width: 320px; max-width: 100%"
              />
              <v-btn
                variant="tonal"
                color="primary"
                :disabled="!existingModelId || existingModelId === status.providers.default_model"
                :loading="saving"
                @click="useExistingModel"
              >
                设为默认并继续
              </v-btn>
            </div>
          </div>

          <div class="onboarding-divider">
            <span>{{ status.providers.available_models.length ? '或接入新的模型服务' : '接入模型服务' }}</span>
          </div>

          <v-row dense>
            <v-col cols="12" md="6">
              <v-select
                v-model="modelForm.template"
                :items="templateItems"
                item-title="title"
                item-value="value"
                :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
                label="服务模板"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
                @update:model-value="applyTemplate"
              >
                <template #item="{ props: itemProps, item }">
                  <v-list-item
                    v-bind="itemProps"
                    :title="item.raw.title"
                    :subtitle="item.raw.subtitle"
                  />
                </template>
              </v-select>
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model="modelForm.source_id"
                label="供应商源 ID（自行填写）"
                placeholder="例如 openai / deepseek / gateway"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model="modelForm.api_base"
                label="API Base"
                placeholder="例如 https://api.example.com/v1"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model="modelForm.api_key"
                label="API Key（本地模型可留空）"
                type="password"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
            <v-col cols="12">
              <div class="d-flex align-center justify-space-between mb-2">
                <div class="onboarding-subtitle" style="margin: 0">
                  自定义请求头（可选）
                </div>
                <v-btn
                  size="small"
                  variant="text"
                  prepend-icon="mdi-plus"
                  @click="addHeaderRow"
                >
                  添加请求头
                </v-btn>
              </div>
              <div v-if="headerRows.length" class="onboarding-header-rows mb-3">
                <div
                  v-for="(row, idx) in headerRows"
                  :key="idx"
                  class="onboarding-header-row"
                >
                  <v-text-field
                    v-model="row.key"
                    label="Header 名"
                    placeholder="例如 X-Title / HTTP-Referer"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                  <v-text-field
                    v-model="row.value"
                    label="Header 值"
                    variant="outlined"
                    density="comfortable"
                    hide-details
                  />
                  <v-btn
                    icon
                    variant="text"
                    color="error"
                    title="删除该请求头"
                    @click="removeHeaderRow(idx)"
                  >
                    <v-icon>mdi-delete-outline</v-icon>
                  </v-btn>
                </div>
              </div>
              <div v-else class="field-hint mb-4">
                不需要可留空；需要自定义鉴权或来源标识时再添加。
              </div>
            </v-col>
            <v-col cols="12" md="6">
              <div class="d-flex ga-2 align-start mb-3">
                <v-combobox
                  v-model="modelForm.model"
                  :items="modelSelectItems"
                  item-title="title"
                  item-value="value"
                  :return-object="false"
                  :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
                  label="模型名（可手动输入或获取列表选择）"
                  placeholder="输入模型名称"
                  variant="outlined"
                  density="comfortable"
                  hide-details
                  clearable
                  class="flex-grow-1"
                >
                  <template #item="{ props: itemProps, item }">
                    <v-list-item
                      v-bind="itemProps"
                      :title="item.raw.title"
                      :subtitle="item.raw.subtitle"
                    />
                  </template>
                </v-combobox>
                <v-btn
                  variant="tonal"
                  height="48"
                  class="flex-shrink-0"
                  :loading="fetchingModels"
                  @click="fetchProviderModels"
                >
                  获取模型列表
                </v-btn>
              </div>
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model.number="modelForm.context_tokens"
                type="number"
                min="1000"
                max="2000000"
                label="上下文窗口（tokens）"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
          </v-row>
          <v-alert
            v-if="modelFetchMessage"
            type="success"
            variant="tonal"
            density="compact"
            class="mb-4"
          >
            {{ modelFetchMessage }}
          </v-alert>
          <div class="field-hint mb-4">
            模型 ID 将为 <span class="mono">{{ modelIdPreview }}</span>，保存后会设为默认对话模型。
          </div>
          <div class="onboarding-actions">
            <v-btn variant="text" :disabled="saving" @click="step = 1">上一步</v-btn>
            <v-spacer />
            <v-btn v-if="modelReady" variant="tonal" @click="step = 3">使用当前模型并继续</v-btn>
            <v-btn color="primary" :loading="saving" @click="saveModel">
              保存模型并继续
            </v-btn>
          </div>
        </template>

        <!-- Step 3: bot -->
        <template v-else-if="step === 3">
          <div class="onboarding-title">接入消息渠道</div>
          <div class="onboarding-desc">
            内置「实时聊天（WebChat）」已可直接使用。需要企业微信接入时，填写长连接机器人凭证即可创建并启动。
          </div>
          <v-alert type="info" variant="tonal" density="compact" class="mb-4">
            WebChat 最小可用状态已就绪；企业微信机器人可现在配置，也可以稍后在「机器人」页面配置。
          </v-alert>
          <v-alert
            v-if="status.bots.items.length"
            type="success"
            variant="tonal"
            density="compact"
            class="mb-4"
          >
            已配置机器人：{{ status.bots.items.map((b) => b.name || b.id).join('、') }}
          </v-alert>
          <div class="onboarding-subtitle">快速创建企业微信智能机器人（长连接）</div>
          <v-row dense>
            <v-col cols="12" md="6">
              <v-text-field
                v-model="botForm.id"
                label="实例 ID"
                placeholder="例如 bot-1"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model="botForm.name"
                label="显示名称"
                placeholder="输入显示名称"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model="botForm.bot_id"
                label="BotID"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
            <v-col cols="12" md="6">
              <v-text-field
                v-model="botForm.secret"
                label="Secret"
                type="password"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
          </v-row>
          <div class="onboarding-actions">
            <v-btn variant="text" :disabled="saving" @click="step = 2">上一步</v-btn>
            <v-spacer />
            <v-btn variant="tonal" :disabled="saving" @click="skipBot">稍后配置，直接完成</v-btn>
            <v-btn color="primary" :loading="saving" @click="saveBot">
              创建并启动机器人
            </v-btn>
          </div>
        </template>

        <!-- Step 4: done -->
        <template v-else>
          <div class="onboarding-title">初始化完成</div>
          <div class="onboarding-desc">
            已完成最小可用配置。你可以马上进入实时聊天，或查看管理台概览继续配置 Agent、知识库与自动化。
          </div>
          <div class="onboarding-checks">
            <div v-for="check in status.checks" :key="check.id" class="onboarding-check-row">
              <v-icon
                :color="check.ready ? 'success' : check.optional ? 'warning' : 'error'"
                size="18"
              >
                {{ check.ready ? 'mdi-check-circle' : check.optional ? 'mdi-alert-circle-outline' : 'mdi-close-circle-outline' }}
              </v-icon>
              <div class="onboarding-check-main">
                <div class="font-weight-medium">
                  {{ check.label }}
                  <span v-if="check.optional" class="text-caption muted">（可选）</span>
                </div>
                <div class="text-caption muted">{{ check.detail }}</div>
              </div>
            </div>
          </div>
          <div class="onboarding-actions onboarding-actions--wrap">
            <v-btn variant="text" @click="step = 2">调整模型</v-btn>
            <v-btn variant="text" @click="step = 3">配置机器人</v-btn>
            <v-spacer />
            <v-btn variant="tonal" @click="enter('/overview')">进入概览</v-btn>
            <v-btn color="primary" prepend-icon="mdi-chat-processing-outline" @click="enter('/chat')">
              进入实时聊天
            </v-btn>
          </div>
        </template>
      </v-card>

    </v-container>
  </v-main>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiGet, apiPost } from '@/api/client'
import { useOnboardingStore } from '@/stores/onboarding'
import { useUiStore } from '@/stores/ui'

interface ProviderTemplate {
  id: string
  name: string
  type: string
  api_base: string
  description?: string
}

const router = useRouter()
const onboarding = useOnboardingStore()
const ui = useUiStore()
const step = ref(2)
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const templates = ref<ProviderTemplate[]>([])
const existingModelId = ref('')
const fetchingModels = ref(false)
const providerModels = ref<Array<{ id: string; type?: string; api_base?: string }>>([])
const modelFetchMessage = ref('')
const headerRows = ref<Array<{ key: string; value: string }>>([])

const modelForm = reactive({
  template: 'custom',
  source_id: '',
  api_base: '',
  api_key: '',
  model: '',
  context_tokens: 128000,
})
const botForm = reactive({
  id: '',
  name: '',
  bot_id: '',
  secret: '',
})
const modelReady = computed(() => onboarding.status.model_ready)
const status = computed(() => onboarding.status)
const templateItems = computed(() =>
  templates.value.map((item) => ({
    title: item.name,
    value: item.id,
    subtitle: item.api_base || item.type,
  })),
)
const existingModelItems = computed(() =>
  status.value.providers.available_models.map((item) => ({
    title: item.id,
    value: item.id,
    subtitle: item.model,
  })),
)
const modelSelectItems = computed(() =>
  providerModels.value.map((model) => ({
    title: model.id,
    value: model.id,
    subtitle: model.type || 'chat',
  })),
)
const modelIdPreview = computed(() => {
  const source = String(modelForm.source_id || '').trim()
  const model = String(modelForm.model || '').trim()
  return source && model ? `${source}/${model}` : 'source/model'
})
const steps = computed(() => [
  { id: 'admin', index: 1, label: '管理员账户', done: status.value.admin_ready },
  { id: 'model', index: 2, label: '配置模型', done: status.value.model_ready },
  { id: 'bot', index: 3, label: '消息渠道', done: status.value.bot_ready },
  { id: 'done', index: 4, label: '完成', done: false },
])

function headersPayload(): Record<string, string> {
  const result: Record<string, string> = {}
  for (const row of headerRows.value) {
    const key = String(row.key || '').trim()
    if (key) result[key] = String(row.value || '')
  }
  return result
}

function addHeaderRow() {
  headerRows.value.push({ key: '', value: '' })
}

function removeHeaderRow(index: number) {
  headerRows.value.splice(index, 1)
}

function applyTemplate(id: string) {
  const tpl = templates.value.find((item) => item.id === id)
  if (!tpl) return
  // Template only fills endpoint; users fill the provider source ID themselves.
  modelForm.api_base = tpl.api_base || ''
  providerModels.value = []
  modelFetchMessage.value = ''
}

async function fetchProviderModels() {
  error.value = ''
  modelFetchMessage.value = ''
  if (!modelForm.api_base.trim()) {
    error.value = '请先填写 API Base'
    return
  }
  fetchingModels.value = true
  try {
    const res = await apiPost<{
      models?: Array<{ id: string; type?: string; api_base?: string }>
      count?: number
    }>('/onboarding/provider-models', {
      source_id: modelForm.source_id.trim() || 'onboarding-temporary',
      api_base: modelForm.api_base.trim(),
      api_key: modelForm.api_key.trim(),
      headers: headersPayload(),
    })
    providerModels.value = res.models || []
    if (!providerModels.value.length) {
      modelFetchMessage.value = '接口未返回模型，可手动填写模型名'
    } else {
      modelFetchMessage.value = `已获取 ${providerModels.value.length} 个模型，可在下拉列表中选择`
      const preferred =
        providerModels.value.find((model) => (model.type || 'chat') === 'chat') ||
        providerModels.value[0]
      if (!modelForm.model.trim() && preferred) {
        modelForm.model = preferred.id
      }
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    fetchingModels.value = false
  }
}

async function loadTemplates() {
  try {
    templates.value = await apiGet<ProviderTemplate[]>('/meta/provider-templates')
  } catch {
    templates.value = []
  }
}

async function saveModel() {
  error.value = ''
  notice.value = ''
  if (!modelForm.source_id.trim() || !modelForm.api_base.trim() || !modelForm.model.trim()) {
    error.value = '请填写供应商源 ID、API Base 和模型名'
    return
  }
  saving.value = true
  try {
    await apiPost('/onboarding/model', {
      source_id: modelForm.source_id.trim(),
      api_base: modelForm.api_base.trim(),
      api_key: modelForm.api_key.trim(),
      headers: headersPayload(),
      model: modelForm.model.trim(),
      context_tokens: Number(modelForm.context_tokens || 128000),
    })
    await onboarding.refresh()
    ui.notify('模型已配置并设为默认')
    step.value = 3
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

async function useExistingModel() {
  error.value = ''
  if (!existingModelId.value) return
  saving.value = true
  try {
    await apiPost('/onboarding/default-model', { model_id: existingModelId.value })
    await onboarding.refresh()
    ui.notify('默认模型已更新')
    step.value = 3
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

async function saveBot() {
  error.value = ''
  notice.value = ''
  if (!botForm.id.trim() || !botForm.bot_id.trim() || !botForm.secret.trim()) {
    error.value = '请填写实例 ID、BotID 和 Secret'
    return
  }
  saving.value = true
  try {
    const res = await apiPost<{ started?: boolean; start_error?: string }>('/onboarding/bot', {
      id: botForm.id.trim(),
      name: botForm.name.trim(),
      bot_id: botForm.bot_id.trim(),
      secret: botForm.secret.trim(),
      enable: true,
    })
    await onboarding.refresh()
    if (res.start_error) {
      notice.value = `机器人已保存，但首次连接失败：${res.start_error}。可稍后在「机器人」页面检查凭证并重新启动。`
    } else {
      ui.notify('企业微信机器人已创建并启动')
    }
    step.value = 4
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

function skipBot() {
  error.value = ''
  step.value = 4
}

function enter(path: string) {
  void router.push(path)
}

onMounted(async () => {
  await loadTemplates()
  try {
    await onboarding.ensureLoaded(true)
    if (!status.value.admin_ready) step.value = 1
    else if (!status.value.model_ready) step.value = 2
    else if (!status.value.bot_ready) step.value = 3
    else step.value = 4
    if (!existingModelId.value && status.value.providers.available_models.length) {
      existingModelId.value =
        status.value.providers.default_model ||
        status.value.providers.available_models[0]?.id ||
        ''
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.onboarding-page {
  min-height: 100vh;
  background:
    radial-gradient(circle at 20% 0%, rgba(var(--v-theme-primary), 0.12), transparent 45%),
    rgb(var(--v-theme-containerBg));
}
.onboarding-container {
  max-width: 920px;
  padding-top: 48px;
  padding-bottom: 48px;
}
.onboarding-brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 22px;
}
.onboarding-logo {
  width: 46px;
  height: 46px;
  border-radius: 14px;
  overflow: hidden;
  box-shadow: 0 6px 18px rgba(55, 210, 230, 0.26);
}
.onboarding-logo img {
  width: 100%;
  height: 100%;
  display: block;
}
.onboarding-brand h1 {
  margin: 0;
  font-size: 1.55rem;
  font-weight: 700;
  letter-spacing: -0.02em;
}
.onboarding-brand p {
  margin: 3px 0 0;
  color: var(--alice-muted);
  font-size: 0.86rem;
}
.onboarding-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}
.onboarding-step {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 7px 12px 7px 8px;
  border: 1px solid var(--alice-border);
  border-radius: 999px;
  background: rgb(var(--v-theme-surface));
  color: var(--alice-muted);
  font-size: 12px;
}
.onboarding-step.is-active {
  color: rgb(var(--v-theme-primary));
  border-color: rgba(var(--v-theme-primary), 0.4);
  background: rgba(var(--v-theme-primary), 0.07);
}
.onboarding-step.is-done {
  color: rgb(var(--v-theme-success));
}
.onboarding-step-num {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 999px;
  background: rgba(var(--v-theme-on-surface), 0.07);
  font-size: 11px;
  font-weight: 600;
}
.onboarding-step.is-active .onboarding-step-num {
  background: rgb(var(--v-theme-primary));
  color: white;
}
.onboarding-step.is-done .onboarding-step-num {
  background: rgba(var(--v-theme-success), 0.15);
}
.onboarding-card {
  border-radius: 22px !important;
  border-color: var(--alice-border) !important;
  background: rgb(var(--v-theme-surface));
  box-shadow: 0 12px 40px rgba(15, 23, 42, 0.06) !important;
}
.onboarding-title {
  font-size: 1.2rem;
  font-weight: 650;
  margin-bottom: 6px;
}
.onboarding-desc {
  color: var(--alice-muted);
  font-size: 0.88rem;
  line-height: 1.65;
  margin-bottom: 18px;
}
.onboarding-subtitle {
  font-size: 0.9rem;
  font-weight: 600;
  margin: 4px 0 10px;
}
.onboarding-existing {
  padding: 14px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
  margin-bottom: 16px;
}
.onboarding-divider {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--alice-subtle);
  font-size: 12px;
  margin: 16px 0;
}
.onboarding-divider::before,
.onboarding-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--alice-border);
}
.onboarding-ready-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  margin-bottom: 18px;
  font-size: 13px;
}
.onboarding-header-rows {
  display: grid;
  gap: 8px;
}
.onboarding-header-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) auto;
  gap: 8px;
  align-items: center;
}
.onboarding-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
}
.onboarding-actions--wrap {
  flex-wrap: wrap;
}
.onboarding-checks {
  display: grid;
  gap: 10px;
  margin-bottom: 18px;
}
.onboarding-check-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 12px;
}
.onboarding-check-main {
  min-width: 0;
}
</style>
