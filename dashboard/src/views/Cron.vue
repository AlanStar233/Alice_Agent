<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">定时任务</h2>
        <div class="page-subtitle">
          定时唤醒 Agent 执行任务并把结果主动发送到指定会话，支持 cron / 固定间隔 / 一次性任务
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">新建任务</v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <v-card class="section-card">
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>任务</th>
            <th>创建者</th>
            <th>目标会话</th>
            <th>调度</th>
            <th>下次执行</th>
            <th>上次执行</th>
            <th>状态</th>
            <th style="width: 220px" />
          </tr>
        </thead>
        <tbody>
          <tr v-for="job in jobs" :key="job.id">
            <td>
              <div class="font-weight-medium">{{ job.name }}</div>
              <div class="text-caption muted cron-prompt" :title="job.prompt">{{ job.prompt }}</div>
            </td>
            <td>
              <v-chip size="small" variant="tonal" :title="job.created_by || ''">
                {{ job.created_by_label || job.created_by || '未记录' }}
              </v-chip>
            </td>
            <td>
              <div class="text-caption">{{ job.target_alias || job.target_umo }}</div>
              <div v-if="job.target_alias" class="mono text-caption muted">
                {{ shortUmo(job.target_umo) }}
              </div>
            </td>
            <td class="text-caption">
              <div class="mono">{{ scheduleLabel(job) }}</div>
              <div v-if="job.run_at && job.schedule_type === 'once'" class="text-caption muted">
                {{ formatDateTime(job.run_at) }}
              </div>
            </td>
            <td class="text-caption mono">
              {{ job.enabled && job.next_run_at ? formatDateTime(job.next_run_at) : '-' }}
            </td>
            <td class="text-caption mono">
              {{ job.last_run_at ? formatDateTime(job.last_run_at) : '-' }}
            </td>
            <td>
              <div class="d-flex flex-column ga-1">
                <v-chip size="small" :color="job.enabled ? 'success' : 'default'" variant="tonal">
                  {{ job.enabled ? '已启用' : '已禁用' }}
                </v-chip>
                <v-chip
                  v-if="job.last_status"
                  size="x-small"
                  :color="job.last_status === 'ok' ? 'success' : 'error'"
                  variant="tonal"
                >
                  {{ job.last_status === 'ok' ? '上次成功' : '上次失败' }}
                </v-chip>
                <span v-if="job.last_error" class="text-caption text-error cron-error" :title="job.last_error">
                  {{ job.last_error }}
                </span>
              </div>
            </td>
            <td class="text-right">
              <div class="table-actions table-actions--grid">
                <v-btn
                  size="small"
                  color="primary"
                  variant="tonal"
                  prepend-icon="mdi-play"
                  :loading="runningId === job.id"
                  @click="runNow(job)"
                >
                  运行
                </v-btn>
                <v-btn
                  size="small"
                  :color="job.enabled ? 'warning' : 'success'"
                  variant="tonal"
                  prepend-icon="mdi-power"
                  @click="toggleJob(job)"
                >
                  {{ job.enabled ? '禁用' : '启用' }}
                </v-btn>
                <v-btn
                  size="small"
                  variant="tonal"
                  prepend-icon="mdi-pencil-outline"
                  @click="openEdit(job)"
                >
                  编辑
                </v-btn>
                <v-btn
                  size="small"
                  color="error"
                  variant="tonal"
                  prepend-icon="mdi-delete-outline"
                  @click="deleteTarget = job"
                >
                  删除
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!jobs.length && !loading">
            <td colspan="8" class="text-center muted py-10">
              还没有定时任务，点击右上角「新建任务」
            </td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <v-dialog v-model="dialog" max-width="720">
      <v-card class="pa-6">
        <div class="text-h6 mb-4">{{ editingId ? '编辑定时任务' : '新建定时任务' }}</div>
        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>
        <v-text-field
          v-model="form.name"
          label="任务名称"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />
        <v-combobox
          v-model="form.target_umo"
          :items="targets"
          item-title="title"
          item-value="value"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          label="目标会话（可选择已有会话或输入 UMO）"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        >
          <template #item="{ props, item }">
            <v-list-item v-bind="props" :title="item.raw.title" :subtitle="item.raw.subtitle" />
          </template>
        </v-combobox>

        <div class="text-subtitle-2 mb-2">调度方式</div>
        <div class="d-flex ga-2 mb-3 flex-wrap">
          <v-btn
            v-for="opt in scheduleOptions"
            :key="opt.value"
            size="small"
            :variant="form.schedule_type === opt.value ? 'flat' : 'tonal'"
            :color="form.schedule_type === opt.value ? 'primary' : undefined"
            @click="form.schedule_type = opt.value"
          >
            {{ opt.label }}
          </v-btn>
        </div>

        <v-text-field
          v-if="form.schedule_type === 'cron'"
          v-model="form.cron_expr"
          label="Cron 表达式（分 时 日 月 周，本机时区）"
          placeholder="0 9 * * 1-5"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        >
          <template #append-inner>
            <span class="text-caption muted">5 字段</span>
          </template>
        </v-text-field>
        <v-text-field
          v-else-if="form.schedule_type === 'interval'"
          v-model.number="form.interval_seconds"
          type="number"
          min="5"
          label="间隔秒数（最小 5 秒）"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />
        <v-text-field
          v-else
          v-model="form.run_at_local"
          type="datetime-local"
          label="执行时间（本机时区）"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-3"
        />

        <v-textarea
          v-model="form.prompt"
          label="任务指令（发送给 Agent 的提示词）"
          variant="outlined"
          density="comfortable"
          hide-details
          rows="4"
          auto-grow
          class="mb-3"
        />
        <v-switch v-model="form.enabled" label="启用任务" hide-details class="mb-4" />
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn color="primary" :loading="saving" @click="save">保存任务</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-alert
      v-if="runResult"
      :type="runResult.ok ? 'success' : 'error'"
      variant="tonal"
      density="compact"
      closable
      class="mt-3"
      @click:close="runResult = null"
    >
      <template v-if="runResult.ok">
        任务已执行 · {{ runResult.chars || 0 }} 字符 ·
        <span class="mono">{{ runResult.trace_id }}</span>
      </template>
      <template v-else>任务执行失败：{{ runResult.error }}</template>
    </v-alert>

    <v-dialog :model-value="Boolean(deleteTarget)" max-width="440">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">删除定时任务</div>
        <div class="text-body-2 muted mb-4">确认删除「{{ deleteTarget?.name }}」？</div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="deleteTarget = null">取消</v-btn>
          <v-btn color="error" :loading="deleting" @click="removeJob">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPatch, apiPost } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/time'

interface Job {
  id: string
  name: string
  schedule_type: 'cron' | 'interval' | 'once'
  cron_expr: string
  interval_seconds: number
  run_at?: number | null
  target_umo: string
  target_alias?: string
  prompt: string
  enabled: boolean
  next_run_at?: number | null
  last_run_at?: number | null
  last_status?: string
  last_error?: string
  created_by?: string
  created_by_label?: string
}
interface Target {
  value: string
  title: string
  subtitle?: string
}

const ui = useUiStore()
const jobs = ref<Job[]>([])
const targets = ref<Target[]>([])
const loading = ref(true)
const error = ref('')
const dialog = ref(false)
const saving = ref(false)
const editingId = ref('')
const formError = ref('')
const runningId = ref('')
const runResult = ref<{ ok: boolean; chars?: number; trace_id?: string; error?: string } | null>(null)
const deleteTarget = ref<Job | null>(null)
const deleting = ref(false)
const scheduleOptions: Array<{ value: 'cron' | 'interval' | 'once'; label: string }> = [
  { value: 'cron', label: 'Cron 表达式' },
  { value: 'interval', label: '固定间隔' },
  { value: 'once', label: '一次性' },
]

const form = reactive({
  name: '',
  target_umo: '',
  schedule_type: 'cron' as 'cron' | 'interval' | 'once',
  cron_expr: '',
  interval_seconds: 3600,
  run_at_local: '',
  prompt: '',
  enabled: true,
})

function shortUmo(umo: string): string {
  const parts = String(umo || '').split(':')
  return parts.length >= 4 ? `${parts[0]}:${parts[1]}:${parts[2]}:…` : umo
}

function scheduleLabel(job: Job): string {
  if (job.schedule_type === 'cron') return job.cron_expr || '-'
  if (job.schedule_type === 'interval') return `每 ${job.interval_seconds} 秒`
  return '一次性'
}

function toLocalInput(timestamp?: number | null): string {
  if (!timestamp) return ''
  const d = new Date(timestamp * 1000)
  const pad = (v: number) => String(v).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [jobRes, targetRes] = await Promise.all([
      apiGet<Job[]>('/cron/jobs'),
      apiGet<Target[]>('/push/targets').catch(() => [] as Target[]),
    ])
    jobs.value = jobRes || []
    targets.value = targetRes || []
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = ''
  form.name = ''
  form.target_umo = ''
  form.schedule_type = 'cron'
  form.cron_expr = ''
  form.interval_seconds = 3600
  form.run_at_local = ''
  form.prompt = ''
  form.enabled = true
  formError.value = ''
  dialog.value = true
}

function openEdit(job: Job) {
  editingId.value = job.id
  form.name = job.name
  form.target_umo = job.target_umo
  form.schedule_type = job.schedule_type
  form.cron_expr = job.cron_expr || ''
  form.interval_seconds = job.interval_seconds || 3600
  form.run_at_local = toLocalInput(job.run_at)
  form.prompt = job.prompt
  form.enabled = job.enabled
  formError.value = ''
  dialog.value = true
}

async function save() {
  saving.value = true
  formError.value = ''
  const payload: Record<string, any> = {
    name: form.name,
    target_umo: form.target_umo,
    schedule_type: form.schedule_type,
    prompt: form.prompt,
    enabled: form.enabled,
  }
  if (form.schedule_type === 'cron') {
    payload.cron_expr = form.cron_expr
  } else if (form.schedule_type === 'interval') {
    payload.interval_seconds = Number(form.interval_seconds)
  } else {
    const parsed = new Date(form.run_at_local).getTime()
    if (!form.run_at_local || Number.isNaN(parsed)) {
      formError.value = '请选择执行时间'
      saving.value = false
      return
    }
    payload.run_at = Math.floor(parsed / 1000)
  }
  try {
    if (editingId.value) {
      await apiPatch(`/cron/jobs/${encodeURIComponent(editingId.value)}`, payload)
      ui.notify('定时任务已保存')
    } else {
      await apiPost('/cron/jobs', payload)
      ui.notify('定时任务已创建')
    }
    dialog.value = false
    await load()
  } catch (err) {
    formError.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

async function toggleJob(job: Job) {
  try {
    await apiPatch(`/cron/jobs/${encodeURIComponent(job.id)}`, { enabled: !job.enabled })
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function runNow(job: Job) {
  runningId.value = job.id
  runResult.value = null
  try {
    const res = await apiPost<{ ok: boolean; chars?: number; trace_id?: string; error?: string }>(
      `/cron/jobs/${encodeURIComponent(job.id)}/run`,
    )
    runResult.value = res
    if (!res.ok) {
      ui.notify(res.error || '任务执行失败', 'error')
    } else {
      ui.notify('任务已执行')
    }
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    runningId.value = ''
  }
}

async function removeJob() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await apiDelete(`/cron/jobs/${encodeURIComponent(deleteTarget.value.id)}`)
    deleteTarget.value = null
    ui.notify('定时任务已删除')
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deleting.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.cron-prompt {
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cron-error {
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
