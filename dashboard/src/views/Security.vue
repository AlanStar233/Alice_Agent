<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">安全与审计</h2>
        <div class="page-subtitle">
          白名单、限流、项目信任与操作审计日志（管理台变更与安全事件自动记录）
        </div>
      </div>
      <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loadingAudit" @click="loadAll">
        刷新
      </v-btn>
    </div>

    <v-row class="mb-2">
      <v-col cols="12">
        <v-card class="section-card pa-5">
          <div class="d-flex justify-space-between align-center mb-3">
            <div>
              <h3 class="text-h6 m-0">机器人白名单</h3>
              <div class="field-hint">白名单按机器人实例配置；留空表示允许所有用户/群</div>
            </div>
            <v-btn size="small" variant="tonal" to="/bots">去机器人页编辑</v-btn>
          </div>
          <div v-if="!bots.length" class="text-caption muted py-4">还没有机器人实例</div>
          <div v-for="bot in bots" :key="bot.id" class="whitelist-bot-row">
            <div class="d-flex justify-content-between align-center">
              <div>
                <span class="font-weight-medium">{{ bot.name }}</span>
                <span class="mono text-caption muted ml-2">{{ bot.id }}</span>
              </div>
              <v-chip
                size="x-small"
                :color="(bot.config?.whitelist || []).length ? 'primary' : 'default'"
                variant="tonal"
              >
                {{ bot.config?.whitelist?.length ? `${bot.config.whitelist.length} 项限制` : '未限制' }}
              </v-chip>
            </div>
            <div v-if="(bot.config?.whitelist || []).length" class="mt-2 d-flex flex-wrap ga-1">
              <v-chip
                v-for="item in bot.config?.whitelist || []"
                :key="item"
                size="x-small"
                variant="tonal"
                class="mono"
              >
                {{ item }}
              </v-chip>
            </div>
            <div v-else class="text-caption muted mt-1">
              允许所有消息进入处理；可在机器人配置的「白名单」字段添加用户/群 ID
            </div>
          </div>
        </v-card>
      </v-col>
      <v-col cols="12">
        <ConfigSectionForm section-key="security" />
      </v-col>
    </v-row>

    <AgentPolicyConfig
      section-key="rate_limit"
      scope-hint="可为不同机器人实例配置不同的限流开关、窗口与最大消息数"
    />

    <v-card class="section-card pa-5">
      <div class="d-flex justify-space-between align-center mb-3 flex-wrap ga-2">
        <div>
          <h3 class="text-h6 m-0">审计日志</h3>
          <div class="field-hint">
            记录所有后台变更请求（创建/修改/删除/导入）以及白名单拒绝、限流、指令越权等安全事件
          </div>
        </div>
        <div class="d-flex ga-2 align-center flex-wrap">
          <v-text-field
            v-model="auditFilter"
            placeholder="搜索操作、目标、详情"
            prepend-inner-icon="mdi-magnify"
            density="compact"
            variant="outlined"
            hide-details
            clearable
            style="width: 260px"
            @keyup.enter="loadAudit"
          />
          <v-select
            :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
            v-model="auditAction"
            :items="actionOptions"
            density="compact"
            variant="outlined"
            hide-details
            label="操作类型"
            clearable
            style="width: 240px"
            @update:model-value="loadAudit"
          />
          <v-btn variant="tonal" :loading="loadingAudit" @click="loadAudit">查询</v-btn>
        </div>
      </div>
      <v-table density="compact" class="audit-table">
        <thead>
          <tr>
            <th style="width: 185px">时间</th>
            <th style="width: 240px">操作</th>
            <th>目标</th>
            <th style="width: 100px">操作者</th>
            <th style="width: 130px">IP</th>
            <th style="width: 320px">详情</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in auditLogs" :key="row.id">
            <td class="text-caption mono">{{ formatDateTime(row.ts) }}</td>
            <td>
              <v-chip size="small" :color="auditColor(row.action)" variant="tonal" class="mono">
                {{ row.action }}
              </v-chip>
            </td>
            <td class="mono text-caption">{{ row.target || '-' }}</td>
            <td class="text-caption">{{ row.actor || '-' }}</td>
            <td class="mono text-caption">{{ row.ip || '-' }}</td>
            <td>
              <JsonBlock :value="row.detail" :max-height="120" />
            </td>
          </tr>
          <tr v-if="!auditLogs.length">
            <td colspan="6" class="text-center muted py-8">暂无审计记录</td>
          </tr>
        </tbody>
      </v-table>
      <div class="d-flex justify-end mt-2 text-caption muted">
        显示最近 {{ auditLogs.length }} 条记录
      </div>
    </v-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import AgentPolicyConfig from '@/components/common/AgentPolicyConfig.vue'
import ConfigSectionForm from '@/components/common/ConfigSectionForm.vue'
import JsonBlock from '@/components/common/JsonBlock.vue'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/time'

interface BotRow {
  id: string
  name: string
  config?: { whitelist?: string[] }
}
interface AuditRow {
  id: number
  ts: number
  actor: string
  action: string
  target: string
  detail: Record<string, unknown>
  ip: string
}

const ui = useUiStore()
const bots = ref<BotRow[]>([])
const auditLogs = ref<AuditRow[]>([])
const auditFilter = ref('')
const auditAction = ref('')
const loadingAudit = ref(false)
const actionOptions = [
  'POST /api/v1/config',
  'POST /api/v1/bots',
  'POST /api/v1/providers',
  'whitelist_rejected',
  'rate_limited',
  'command_denied',
  'content_safety_blocked',
  'content_safety_flagged',
]

function auditColor(action: string): string {
  if (action.includes('content_safety_blocked')) return 'error'
  if (
    action.includes('rejected') ||
    action.includes('denied') ||
    action.includes('rate_limited') ||
    action.includes('content_safety')
  ) {
    return 'warning'
  }
  if (action.includes('DELETE')) return 'error'
  if (action.includes('POST') || action.includes('PUT') || action.includes('PATCH')) return 'primary'
  return 'default'
}

async function loadBots() {
  try {
    bots.value = await apiGet<BotRow[]>('/bots')
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function loadAudit() {
  loadingAudit.value = true
  try {
    const res = await apiGet<{ items: AuditRow[]; total: number }>('/audit', {
      limit: 300,
      action: auditAction.value || undefined,
      q: auditFilter.value || undefined,
    })
    auditLogs.value = res.items || []
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    loadingAudit.value = false
  }
}

async function loadAll() {
  await Promise.all([loadBots(), loadAudit()])
}

onMounted(loadAll)
</script>

<style scoped>
.whitelist-bot-row {
  padding: 12px 0;
  border-bottom: 1px solid var(--alice-border);
}
.whitelist-bot-row:last-child {
  border-bottom: none;
}
.audit-table :deep(td) {
  vertical-align: top;
}
</style>
