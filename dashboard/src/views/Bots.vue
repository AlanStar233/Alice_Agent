<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">机器人</h2>
        <div class="page-subtitle">支持多个 Adapter 实例同时在线，各自独立封装与运行</div>
      </div>
      <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">创建机器人</v-btn>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" class="mb-4">{{ error }}</v-alert>

    <v-row>
      <v-col v-for="bot in bots" :key="bot.id" cols="12" md="6">
        <v-card class="section-card pa-5">
          <div class="d-flex justify-space-between align-start">
            <div class="d-flex align-start ga-3" style="min-width: 0">
              <AdapterLogo :type="bot.type" :size="42" />
              <div>
                <div class="text-h6">{{ bot.name }}</div>
                <div class="text-caption muted mono mt-1">
                  {{ bot.type }} · {{ bot.id }}
                </div>
              </div>
            </div>
            <v-chip size="small" :color="botStateColor(bot.status?.state)" variant="tonal">
              <v-icon
                size="12"
                start
                :class="{ spin: bot.status?.state === 'connecting' }"
              >
                {{ botStateIcon(bot.status?.state) }}
              </v-icon>
              {{ botStateLabel(bot.status?.state) }}
            </v-chip>
          </div>
          <div v-if="bot.status?.last_error" class="text-error text-caption mt-2">
            {{ bot.status.last_error }}
          </div>
          <div class="d-flex flex-wrap ga-2 mt-4">
            <v-btn
              v-if="bot.status?.state !== 'connected' && bot.status?.state !== 'connecting'"
              size="small"
              color="success"
              variant="tonal"
              :loading="actionLoading === `${bot.id}:start`"
              :disabled="Boolean(actionLoading)"
              @click="action(bot.id, 'start')"
            >
              启动
            </v-btn>
            <v-btn
              v-else
              size="small"
              color="warning"
              variant="tonal"
              :loading="actionLoading === `${bot.id}:stop`"
              :disabled="Boolean(actionLoading)"
              @click="action(bot.id, 'stop')"
            >
              {{ bot.status?.state === 'connecting' ? '停止连接' : '停止' }}
            </v-btn>
            <v-btn
              size="small"
              variant="tonal"
              :loading="actionLoading === `${bot.id}:test`"
              :disabled="Boolean(actionLoading)"
              @click="action(bot.id, 'test')"
            >
              测试连接
            </v-btn>
            <v-btn size="small" variant="tonal" :disabled="Boolean(actionLoading)" @click="openEdit(bot)">
              编辑
            </v-btn>
            <v-spacer />
            <v-btn
              size="small"
              variant="text"
              color="error"
              :disabled="Boolean(actionLoading)"
              @click="askDelete(bot)"
            >
              删除
            </v-btn>
          </div>
        </v-card>
      </v-col>
      <v-col v-if="!bots.length" cols="12">
        <v-card class="section-card pa-8 text-center muted">
          还没有机器人，点击右上角“创建机器人”
        </v-card>
      </v-col>
    </v-row>

    <v-dialog v-model="dialog" max-width="760">
      <v-card class="pa-6">
        <div class="d-flex align-center ga-2 mb-4">
          <AdapterLogo :type="form.type" :size="28" />
          <div class="text-h6">{{ editingId ? '编辑机器人' : '创建机器人' }}</div>
        </div>
        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>
        <v-row dense>
          <v-col cols="12" md="6">
            <v-text-field v-model="form.id" label="实例 ID" :disabled="Boolean(editingId)" placeholder="例如 bot-1" />
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              v-model="form.type"
              :items="adapterItems"
              item-title="title"
              item-value="value"
              label="Adapter 类型"
              :disabled="Boolean(editingId)"
              @update:model-value="onAdapterTypeChange"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                >
                  <template #prepend>
                    <AdapterLogo :type="item.raw.value" :size="30" />
                  </template>
                </v-list-item>
              </template>
              <template #selection="{ item }">
                <div class="d-flex align-center ga-2">
                  <AdapterLogo :type="item.raw.value" :size="22" />
                  <span>{{ item.raw.title }}</span>
                </div>
              </template>
            </v-select>
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field v-model="form.name" label="显示名称" />
          </v-col>
          <v-col cols="12" md="6">
            <v-switch v-model="form.enable" label="保存后启用" hide-details class="mt-1" />
          </v-col>
        </v-row>
        <v-divider class="my-4" />
        <div class="text-subtitle-2 mb-3">Adapter 配置（schema 驱动）</div>
        <div v-if="selectedAdapter" class="text-caption muted mb-3">{{ selectedAdapter.description }}</div>
        <div v-if="selectedAdapter" class="config-form">
          <SchemaForm
            v-model="form.config"
            :fields="selectedAdapter.fields"
            :errors="formFieldErrors"
            :field-suggestions="fieldSuggestions"
          />
        </div>
        <div class="d-flex ga-2 justify-end mt-4">
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn color="primary" :loading="saving" @click="saveBot">保存</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="simulateDialog" max-width="560">
      <v-card class="pa-6">
        <div class="text-h6 mb-4">模拟消息（{{ simulateBotId }}）</div>
        <v-text-field v-model="simulateText" label="用户消息" placeholder="输入测试消息" @keyup.enter="sendSimulate" />
        <div v-if="simulateResult" class="text-caption muted mt-2">
          trace_id: <span class="mono">{{ simulateResult.trace_id }}</span> · umo:
          <span class="mono">{{ simulateResult.umo }}</span>
        </div>
        <div class="d-flex justify-end ga-2 mt-4">
          <v-btn variant="text" @click="simulateDialog = false">关闭</v-btn>
          <v-btn color="primary" :loading="simulating" @click="sendSimulate">发送</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <ConfirmDialog
      v-model="deleteDialog"
      title="删除机器人"
      :message="`确认删除机器人「${deleteTarget?.name || deleteTarget?.id || ''}」？`"
      :detail="deleteTarget?.id"
      :loading="deleting"
      @confirm="confirmDelete"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPatch, apiPost, ApiError } from '@/api/client'
import ConfirmDialog from '@/components/common/ConfirmDialog.vue'
import type { AdapterMeta } from '@/stores/meta'
import { useMetaStore } from '@/stores/meta'
import { useUiStore } from '@/stores/ui'
import { cloneDeep } from '@/utils/schema'
import { botStateColor, botStateIcon, botStateLabel } from '@/utils/status'
import AdapterLogo from '@/components/common/AdapterLogo.vue'
import SchemaForm from '@/components/schema-form/SchemaForm.vue'

interface BotItem {
  id: string
  type: string
  name: string
  enable: boolean
  config: Record<string, any>
  status?: { state?: string; last_error?: string }
}

const meta = useMetaStore()
const ui = useUiStore()
const bots = ref<BotItem[]>([])
const error = ref('')
const dialog = ref(false)
const saving = ref(false)
const editingId = ref('')
const formError = ref('')
const formFieldErrors = ref<Array<{ field: string; message: string }>>([])
const form = reactive<{ id: string; type: string; name: string; enable: boolean; config: Record<string, any> }>({
  id: '',
  type: 'wecom_ai_bot',
  name: '',
  enable: true,
  config: {},
})
const simulateDialog = ref(false)
const simulateBotId = ref('')
const simulateText = ref('')
const simulateResult = ref<{ trace_id: string; umo: string } | null>(null)
const simulating = ref(false)
const actionLoading = ref('')
const deleteDialog = ref(false)
const deleteTarget = ref<BotItem | null>(null)
const deleting = ref(false)
const fieldSuggestions = ref<
  Record<string, Array<{ title: string; value: string; subtitle?: string }>>
>({ knowledge_scope: [] })
let statusPollTimer: number | undefined

const adapterItems = computed(() =>
  meta.adapters.map((a) => ({ title: a.name, value: a.type, subtitle: a.description })),
)
const selectedAdapter = computed<AdapterMeta | undefined>(() =>
  meta.adapters.find((a) => a.type === form.type),
)

async function load(silent = false) {
  if (!silent) error.value = ''
  try {
    await meta.ensureLoaded()
    bots.value = await apiGet<BotItem[]>('/bots')
    scheduleStatusPoll()
  } catch (err) {
    if (!silent) error.value = err instanceof Error ? err.message : String(err)
  }
}

function scheduleStatusPoll() {
  if (statusPollTimer) {
    window.clearTimeout(statusPollTimer)
    statusPollTimer = undefined
  }
  if (!bots.value.some((bot) => bot.status?.state === 'connecting')) return
  statusPollTimer = window.setTimeout(() => {
    void load(true)
  }, 1000)
}

function defaultsForAdapter(adapter: AdapterMeta | undefined) {
  const cfg: Record<string, any> = {}
  for (const field of adapter?.fields || []) {
    if (field.default !== undefined) {
      cfg[field.key] = cloneDeep(field.default)
    } else if (field.type === 'bool') cfg[field.key] = false
    else if (field.type === 'list') cfg[field.key] = []
    else if (field.type === 'dict') cfg[field.key] = {}
    else if (field.type === 'int' || field.type === 'float') cfg[field.key] = 0
    else cfg[field.key] = ''
  }
  return cfg
}

function onAdapterTypeChange() {
  form.config = defaultsForAdapter(selectedAdapter.value)
}

function openCreate() {
  editingId.value = ''
  form.id = ''
  form.type = meta.adapters[0]?.type || 'wecom_ai_bot'
  form.name = ''
  form.enable = true
  form.config = defaultsForAdapter(selectedAdapter.value)
  formError.value = ''
  formFieldErrors.value = []
  dialog.value = true
}

function openEdit(bot: BotItem) {
  editingId.value = bot.id
  form.id = bot.id
  form.type = bot.type
  form.name = bot.name
  form.enable = bot.enable
  form.config = cloneDeep(bot.config || {})
  formError.value = ''
  formFieldErrors.value = []
  dialog.value = true
}

async function saveBot() {
  saving.value = true
  formError.value = ''
  formFieldErrors.value = []
  try {
    if (editingId.value) {
      await apiPatch(`/bots/${editingId.value}`, {
        name: form.name,
        enable: form.enable,
        config: form.config,
      })
    } else {
      await apiPost('/bots', {
        id: form.id,
        type: form.type,
        name: form.name,
        enable: form.enable,
        config: form.config,
      })
    }
    dialog.value = false
    ui.notify('机器人已保存')
    await load()
  } catch (err) {
    if (err instanceof ApiError && err.code === 'validation_error' && Array.isArray(err.details)) {
      formFieldErrors.value = (err.details as Array<{ field: string; message: string }>).map((d) => ({
        field: d.field.startsWith('config.') ? d.field.slice('config.'.length) : d.field,
        message: d.message,
      }))
      formError.value = '配置校验失败，请检查标红字段'
    } else {
      formError.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    saving.value = false
  }
}

async function action(botId: string, kind: 'start' | 'stop' | 'test') {
  actionLoading.value = `${botId}:${kind}`
  try {
    const res = await apiPost<any>(`/bots/${botId}/${kind}`)
    if (kind === 'test') {
      const failed = (res.checks || []).filter((c: any) => !c.ok)
      ui.notify(
        failed.length
          ? `检查未通过: ${failed.map((c: any) => c.name).join(', ')}`
          : '检查通过',
        failed.length ? 'warning' : 'success',
      )
    } else {
      ui.notify(kind === 'start' ? '已提交启动，正在连接…' : '已停止')
    }
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    actionLoading.value = ''
    await load(true)
  }
}

function askDelete(bot: BotItem) {
  deleteTarget.value = bot
  deleteDialog.value = true
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await apiDelete(`/bots/${deleteTarget.value.id}`)
    deleteDialog.value = false
    deleteTarget.value = null
    ui.notify('已删除')
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deleting.value = false
  }
}

function openSimulate(botId: string) {
  simulateBotId.value = botId
  simulateText.value = ''
  simulateResult.value = null
  simulateDialog.value = true
}

async function sendSimulate() {
  simulating.value = true
  try {
    simulateResult.value = await apiPost(`/bots/${simulateBotId.value}/simulate`, {
      text: simulateText.value,
      user_id: 'local',
    })
    ui.notify('消息已发送，可在“会话”与“Trace”查看结果')
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    simulating.value = false
  }
}

async function loadKnowledgeOptions() {
  try {
    const [kbs, external] = await Promise.all([
      apiGet<Array<{ id: string; name: string; document_count?: number }>>('/knowledge-bases'),
      apiGet<Array<{ id: string; name?: string; type?: string; api_base?: string }>>(
        '/knowledge/external',
      ).catch(() => []),
    ])
    fieldSuggestions.value = {
      knowledge_scope: [
        ...(kbs || []).map((kb) => ({
          title: `内置 · ${kb.name}`,
          value: kb.id,
          subtitle: `${kb.id} · ${kb.document_count || 0} 个文档`,
        })),
        ...(external || []).map((provider) => ({
          title: `外部 · ${provider.name || provider.id}`,
          value: provider.id,
          subtitle: `${provider.type || 'external'} · ${provider.api_base || ''}`,
        })),
      ],
    }
  } catch {
    // Knowledge options are optional; manual input still works.
  }
}

onMounted(() => {
  void load()
  void loadKnowledgeOptions()
})

onUnmounted(() => {
  if (statusPollTimer) window.clearTimeout(statusPollTimer)
})
</script>
