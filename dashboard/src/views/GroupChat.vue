<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">群聊配置</h2>
        <div class="page-subtitle">
          群聊上下文缓存、主动回复策略，以及按群/机器人实例覆盖的群级别配置
        </div>
      </div>
      <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="loadOverrides">
        刷新
      </v-btn>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <AgentScopeSelect
      v-model="policyScope"
      :items="policyScopeOptions"
      :loading="policyLoading"
      hint="选择「全局」设置所有群聊默认策略；选择具体 Agent（机器人实例）可单独覆盖回复策略、积极性与群聊上下文配置"
    />
    <ConfigSectionForm
      :key="`group-policy-${policyScope}`"
      section-key="group_chat"
      :bot-id="selectedPolicyBotId"
      :endpoint="policyEndpoint"
      @saved="loadPolicyBots"
    />

    <div class="section-head-row group-list-head">
      <div>
        <div class="dashboard-section-title">群级别覆盖</div>
        <div class="section-subtitle">
          在全局或 Agent 级策略之上，按群 UMO、UMO 前缀、群 ID 或机器人实例进一步覆盖；优先级数值越大越先匹配
        </div>
      </div>
      <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">新建群配置</v-btn>
    </div>

    <v-card class="section-card">
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>群配置</th>
            <th>匹配条件</th>
            <th>回复策略</th>
            <th>模型与指令</th>
            <th style="width: 100px">状态</th>
            <th style="width: 250px" />
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in overrides" :key="item.id">
            <td>
              <div class="d-flex align-center ga-2 flex-wrap">
                <span class="font-weight-medium">{{ item.name || item.id }}</span>
                <span class="text-caption muted mono">{{ item.id }}</span>
              </div>
              <div v-if="item.priority" class="text-caption muted mt-1">
                优先级 {{ item.priority }}
              </div>
            </td>
            <td>
              <div class="d-flex flex-wrap ga-1">
                <v-chip
                  v-for="cond in matchLabels(item)"
                  :key="cond.label"
                  size="x-small"
                  variant="tonal"
                  :title="cond.full"
                >
                  {{ cond.label }}
                </v-chip>
              </div>
            </td>
            <td>
              <v-chip size="small" variant="tonal" color="primary">
                {{ replyModeLabel(item.reply_mode) }}
              </v-chip>
              <div class="text-caption muted mt-1">
                <template v-if="item.reply_mode === 'smart'">
                  积极性 {{ item.proactivity_percent !== undefined && item.proactivity_percent >= 0 ? `${item.proactivity_percent}%` : '继承全局' }}
                </template>
                <template v-else-if="item.reply_keywords?.length">
                  关键词：{{ shortList(item.reply_keywords) }}
                </template>
                <template v-else-if="item.wake_words?.length">
                  唤醒词：{{ shortList(item.wake_words) }}
                </template>
                <template v-else>
                  {{ item.cooldown_seconds !== undefined && item.cooldown_seconds >= 0 ? `冷却 ${item.cooldown_seconds}s` : '策略字段按需继承全局' }}
                </template>
              </div>
            </td>
            <td>
              <div class="text-caption">
                {{ item.model_id || '继承模型' }}
              </div>
              <div v-if="item.system_prompt" class="text-caption muted prompt-preview" :title="item.system_prompt">
                {{ item.system_prompt }}
              </div>
              <div v-else class="text-caption muted">继承全局 Prompt</div>
            </td>
            <td>
              <v-chip
                size="small"
                :color="item.enabled !== false ? 'success' : 'default'"
                variant="tonal"
              >
                {{ item.enabled !== false ? '已启用' : '已禁用' }}
              </v-chip>
            </td>
            <td class="text-right">
              <div class="table-actions">
                <v-btn
                  size="small"
                  :color="item.enabled !== false ? 'warning' : 'success'"
                  variant="tonal"
                  :loading="togglingId === item.id"
                  @click="toggleOverride(item)"
                >
                  {{ item.enabled !== false ? '禁用' : '启用' }}
                </v-btn>
                <v-btn
                  size="small"
                  color="primary"
                  variant="tonal"
                  prepend-icon="mdi-pencil-outline"
                  @click="openEdit(item)"
                >
                  编辑
                </v-btn>
                <v-btn
                  size="small"
                  color="error"
                  variant="tonal"
                  prepend-icon="mdi-delete-outline"
                  @click="deleteTarget = item"
                >
                  删除
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!overrides.length && !loading">
            <td colspan="6" class="text-center muted py-10">
              还没有群级别覆盖；未命中覆盖的群聊使用上方全局群聊策略
            </td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <v-dialog v-model="dialog" max-width="760" scrollable>
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div class="text-h6 font-weight-semibold">
            {{ editingId ? '编辑群配置' : '新建群配置' }}
          </div>
          <v-btn icon variant="text" size="small" @click="dialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>
        <v-row dense>
          <v-col cols="12" md="5">
            <v-text-field
              v-model="form.name"
              label="配置名称"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="4">
            <v-text-field
              v-model="form.id"
              label="配置 ID（留空自动生成）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
              :disabled="Boolean(editingId)"
            />
          </v-col>
          <v-col cols="12" md="3">
            <v-text-field
              v-model.number="form.priority"
              type="number"
              min="0"
              label="优先级"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.umo"
              :items="groupUmoOptions"
              item-title="title"
              item-value="value"
              :return-object="false"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="群 UMO 精确匹配（可选）"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              class="mb-3"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-combobox>
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="form.umo_prefix"
              label="UMO 前缀匹配（可选）"
              placeholder="wecom_ai_bot:bot-1:group:"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="form.group_id"
              label="群 ID（可选）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.bot_id"
              :items="botOptions"
              item-title="title"
              item-value="value"
              :return-object="false"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="机器人实例（可选）"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              class="mb-3"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-combobox>
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              v-model="form.reply_mode"
              :items="replyModeOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="群聊回复策略"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model.number="form.cooldown_seconds"
              type="number"
              min="-1"
              max="3600"
              label="群回复冷却秒数（-1 继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <template v-if="form.reply_mode === 'smart'">
            <v-col cols="12" md="6">
              <v-text-field
                v-model.number="form.proactivity_percent"
                type="number"
                min="-1"
                max="100"
                label="主动回复积极性%（-1 继承）"
                variant="outlined"
                density="comfortable"
                hide-details
                class="mb-3"
              />
            </v-col>
            <v-col cols="12">
              <v-textarea
                v-model="form.smart_reply_prompt"
                label="智能回复提示词（留空继承全局）"
                variant="outlined"
                density="comfortable"
                hide-details
                rows="3"
                auto-grow
                class="mb-3"
              />
            </v-col>
          </template>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.reply_keywords"
              :items="[]"
              label="主动回复关键词（可多项）"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              variant="outlined"
              density="comfortable"
              hide-details
              multiple
              chips
              closable-chips
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.wake_words"
              :items="[]"
              label="额外唤醒词（可多项）"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              variant="outlined"
              density="comfortable"
              hide-details
              multiple
              chips
              closable-chips
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="form.model_id"
              :items="modelOptions"
              item-title="title"
              item-value="value"
              :return-object="false"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="群专属模型（留空继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              class="mb-3"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-combobox>
          </v-col>
          <v-col cols="12">
            <v-textarea
              v-model="form.system_prompt"
              label="群专属指令（附加到 System Prompt，留空继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              rows="4"
              auto-grow
              class="mb-3"
            />
          </v-col>
        </v-row>
        <div class="d-flex justify-space-between align-center mt-3">
          <v-switch v-model="form.enabled" label="启用该群配置" hide-details />
          <div class="d-flex ga-2">
            <v-btn variant="text" @click="dialog = false">取消</v-btn>
            <v-btn color="primary" :loading="saving" @click="saveOverride">保存群配置</v-btn>
          </div>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog :model-value="Boolean(deleteTarget)" max-width="440">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">删除群配置</div>
        <div class="text-body-2 muted mb-4">
          确认删除「{{ deleteTarget?.name || deleteTarget?.id }}」？
        </div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="deleteTarget = null">取消</v-btn>
          <v-btn color="error" :loading="saving" @click="confirmDelete">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPost, apiPut } from '@/api/client'
import AgentScopeSelect from '@/components/common/AgentScopeSelect.vue'
import ConfigSectionForm from '@/components/common/ConfigSectionForm.vue'
import { useUiStore } from '@/stores/ui'

interface GroupOverride {
  id?: string
  name?: string
  enabled?: boolean
  priority?: number
  umo?: string
  umo_prefix?: string
  group_id?: string
  bot_id?: string
  reply_mode?: string
  reply_keywords?: string[]
  wake_words?: string[]
  cooldown_seconds?: number
  proactivity_percent?: number
  smart_reply_prompt?: string
  system_prompt?: string
  model_id?: string
}

interface SelectItem {
  title: string
  value: string
  subtitle?: string
}

interface BotGroupPolicy {
  id: string
  name: string
  type: string
  enable?: boolean
  has_override: boolean
}

const GLOBAL_POLICY_SCOPE = '__global__'

const ui = useUiStore()
const loading = ref(true)
const error = ref('')
const saving = ref(false)
const togglingId = ref('')
const overrides = ref<GroupOverride[]>([])
const policyBots = ref<BotGroupPolicy[]>([])
const policyScope = ref(GLOBAL_POLICY_SCOPE)
const policyLoading = ref(true)
const selectedPolicyBotId = computed(() =>
  policyScope.value === GLOBAL_POLICY_SCOPE ? undefined : policyScope.value,
)
const policyEndpoint = computed(() =>
  selectedPolicyBotId.value
    ? `/bot-group-chat-policies/${encodeURIComponent(selectedPolicyBotId.value)}`
    : undefined,
)
const policyScopeOptions = computed(() => [
  {
    title: '全局',
    value: GLOBAL_POLICY_SCOPE,
    subtitle: '未单独配置的 Agent 使用此策略',
  },
  ...policyBots.value.map((bot) => ({
    title: bot.name || bot.id,
    value: bot.id,
    subtitle: `${bot.type} · ${bot.has_override ? '已独立配置' : '继承全局'}`,
  })),
])
const modelOptions = ref<SelectItem[]>([])
const botOptions = ref<SelectItem[]>([])
const groupUmoOptions = ref<SelectItem[]>([])
const dialog = ref(false)
const editingId = ref('')
const formError = ref('')
const deleteTarget = ref<GroupOverride | null>(null)

const form = reactive({
  id: '',
  name: '',
  enabled: true,
  priority: 0,
  umo: '',
  umo_prefix: '',
  group_id: '',
  bot_id: '',
  reply_mode: 'inherit',
  reply_keywords: [] as string[],
  wake_words: [] as string[],
  cooldown_seconds: -1,
  proactivity_percent: -1,
  smart_reply_prompt: '',
  system_prompt: '',
  model_id: '',
})

const replyModeOptions = [
  { title: '继承全局策略', value: 'inherit' },
  { title: '主动回复所有群消息', value: 'all' },
  { title: '仅被 @ 或命中唤醒词时回复', value: 'mention' },
  { title: '命中关键词时回复', value: 'keyword' },
  { title: '智能策略（Agent 判断是否主动回复）', value: 'smart' },
  { title: '不主动回复（仅记录上下文）', value: 'disabled' },
]

function replyModeLabel(mode?: string) {
  return (
    replyModeOptions.find((item) => item.value === (mode || 'inherit'))?.title ||
    mode ||
    '继承全局策略'
  )
}

function shortList(values?: string[]) {
  const list = values || []
  return list.length > 3 ? `${list.slice(0, 3).join('、')} 等 ${list.length} 项` : list.join('、')
}

function matchLabels(item: GroupOverride) {
  const result: Array<{ label: string; full?: string }> = []
  if (item.umo) result.push({ label: `UMO ${item.umo}`, full: item.umo })
  if (item.umo_prefix) result.push({ label: `前缀 ${item.umo_prefix}`, full: item.umo_prefix })
  if (item.group_id) result.push({ label: `群 ${item.group_id}`, full: item.group_id })
  if (item.bot_id) result.push({ label: `机器人 ${item.bot_id}`, full: item.bot_id })
  if (!result.length) result.push({ label: '全部群聊' })
  return result.map((row) => ({
    ...row,
    label: row.label.length > 34 ? `${row.label.slice(0, 33)}…` : row.label,
  }))
}

async function loadPolicyBots() {
  policyLoading.value = true
  try {
    const res = await apiGet<{ bots?: BotGroupPolicy[] }>('/bot-group-chat-policies')
    policyBots.value = res.bots || []
    if (
      policyScope.value !== GLOBAL_POLICY_SCOPE &&
      !policyBots.value.some((bot) => bot.id === policyScope.value)
    ) {
      policyScope.value = GLOBAL_POLICY_SCOPE
    }
  } catch {
    policyBots.value = []
  } finally {
    policyLoading.value = false
  }
}

async function loadOverrides() {
  loading.value = true
  error.value = ''
  try {
    overrides.value = await apiGet<GroupOverride[]>('/group-chat/overrides')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function loadOptions() {
  try {
    const [providers, bots, sessions] = await Promise.all([
      apiGet<{ models?: Array<{ id: string; model?: string; enable?: boolean; model_type?: string }> }>(
        '/providers',
      ).catch(() => ({ models: [] })),
      apiGet<Array<{ id: string; name: string; type: string }>>('/bots').catch(() => []),
      apiGet<Array<{ umo: string; alias?: string; title?: string }>>('/sessions').catch(() => []),
    ])
    modelOptions.value = (providers.models || [])
      .filter((model) => model.enable !== false && (!model.model_type || model.model_type === 'chat'))
      .map((model) => ({ title: model.id, value: model.id, subtitle: model.model || '' }))
    botOptions.value = (bots || []).map((bot) => ({
      title: bot.name || bot.id,
      value: bot.id,
      subtitle: `${bot.type} · ${bot.id}`,
    }))
    const seen = new Set<string>()
    const grouUmos: SelectItem[] = []
    for (const session of sessions || []) {
      const umo = String(session.umo || '')
      if (!umo.includes(':group:') || seen.has(umo)) continue
      seen.add(umo)
      grouUmos.push({
        title: session.alias || session.title || umo,
        value: umo,
        subtitle: umo,
      })
    }
    groupUmoOptions.value = grouUmos
  } catch {
    // Options are optional; manual input still works.
  }
}

function openCreate() {
  editingId.value = ''
  Object.assign(form, {
    id: '',
    name: '',
    enabled: true,
    priority: 0,
    umo: '',
    umo_prefix: '',
    group_id: '',
    bot_id: '',
    reply_mode: 'inherit',
    reply_keywords: [],
    wake_words: [],
    cooldown_seconds: -1,
    proactivity_percent: -1,
    smart_reply_prompt: '',
    system_prompt: '',
    model_id: '',
  })
  formError.value = ''
  dialog.value = true
}

function openEdit(item: GroupOverride) {
  editingId.value = String(item.id || '')
  Object.assign(form, {
    id: String(item.id || ''),
    name: String(item.name || ''),
    enabled: item.enabled !== false,
    priority: Number(item.priority || 0),
    umo: String(item.umo || ''),
    umo_prefix: String(item.umo_prefix || ''),
    group_id: String(item.group_id || ''),
    bot_id: String(item.bot_id || ''),
    reply_mode: String(item.reply_mode || 'inherit'),
    reply_keywords: Array.isArray(item.reply_keywords) ? [...item.reply_keywords] : [],
    wake_words: Array.isArray(item.wake_words) ? [...item.wake_words] : [],
    cooldown_seconds:
      item.cooldown_seconds === undefined || item.cooldown_seconds === null
        ? -1
        : Number(item.cooldown_seconds),
    proactivity_percent:
      item.proactivity_percent === undefined || item.proactivity_percent === null
        ? -1
        : Number(item.proactivity_percent),
    smart_reply_prompt: String(item.smart_reply_prompt || ''),
    system_prompt: String(item.system_prompt || ''),
    model_id: String(item.model_id || ''),
  })
  formError.value = ''
  dialog.value = true
}

function cleanStringList(values: unknown): string[] {
  if (!Array.isArray(values)) return []
  return values
    .map((item) => String(item || '').trim())
    .filter(Boolean)
}

async function saveOverride() {
  formError.value = ''
  saving.value = true
  try {
    const payload = {
      id: String(form.id || '').trim(),
      name: String(form.name || '').trim(),
      enabled: Boolean(form.enabled),
      priority: Number(form.priority || 0),
      umo: String(form.umo || '').trim(),
      umo_prefix: String(form.umo_prefix || '').trim(),
      group_id: String(form.group_id || '').trim(),
      bot_id: String(form.bot_id || '').trim(),
      reply_mode: form.reply_mode || 'inherit',
      reply_keywords: cleanStringList(form.reply_keywords),
      wake_words: cleanStringList(form.wake_words),
      cooldown_seconds: Number.isFinite(Number(form.cooldown_seconds))
        ? Math.trunc(Number(form.cooldown_seconds))
        : -1,
      proactivity_percent: Number.isFinite(Number(form.proactivity_percent))
        ? Math.trunc(Number(form.proactivity_percent))
        : -1,
      smart_reply_prompt: String(form.smart_reply_prompt || ''),
      system_prompt: String(form.system_prompt || ''),
      model_id: String(form.model_id || '').trim(),
    }
    if (editingId.value) {
      await apiPut(`/group-chat/overrides/${encodeURIComponent(editingId.value)}`, payload)
      ui.notify('群配置已保存')
    } else {
      await apiPost('/group-chat/overrides', payload)
      ui.notify('群配置已创建')
    }
    dialog.value = false
    await loadOverrides()
  } catch (err) {
    formError.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

async function toggleOverride(item: GroupOverride) {
  if (!item.id) return
  togglingId.value = item.id
  try {
    await apiPut(`/group-chat/overrides/${encodeURIComponent(item.id)}`, {
      ...item,
      enabled: item.enabled === false,
    })
    await loadOverrides()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    togglingId.value = ''
  }
}

async function confirmDelete() {
  if (!deleteTarget.value?.id) return
  saving.value = true
  try {
    await apiDelete(`/group-chat/overrides/${encodeURIComponent(deleteTarget.value.id)}`)
    deleteTarget.value = null
    ui.notify('群配置已删除')
    await loadOverrides()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  void loadPolicyBots()
  void loadOverrides()
  void loadOptions()
})
</script>

<style scoped>
.group-list-head {
  margin-top: 22px;
}
.prompt-preview {
  max-width: 230px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
