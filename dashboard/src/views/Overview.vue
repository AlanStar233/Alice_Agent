<template>
  <div class="dashboard-page">
    <div class="dashboard-shell">
      <div class="dashboard-header">
        <div>
          <h2 class="dashboard-title">概览</h2>
          <div class="dashboard-subtitle">机器人在线状态、实时动态、资源统计与模型用量</div>
        </div>
        <div class="dashboard-header-actions">
          <div class="dashboard-pill">
            <span class="live-dot" :class="{ 'live-dot--on': connected }"></span>
            <span>{{ connected ? '实时更新中' : '自动轮询中' }} · {{ lastRefresh || '--:--:--' }}</span>
          </div>
          <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load(false)">
            刷新
          </v-btn>
        </div>
      </div>

      <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
        {{ error }}
      </v-alert>

      <div class="dashboard-overview-grid">
        <div class="dashboard-card dashboard-overview-card">
          <div class="dashboard-card-icon">
            <v-icon size="18">mdi-robot-outline</v-icon>
          </div>
          <div class="dashboard-card-label">机器人实例</div>
          <div class="dashboard-card-value">{{ stats.bots_online }} / {{ stats.bots_total }}</div>
          <div class="dashboard-card-note">在线 / 总数 · {{ botSummary }}</div>
        </div>
        <div class="dashboard-card dashboard-overview-card">
          <div class="dashboard-card-icon">
            <v-icon size="18">mdi-message-text-outline</v-icon>
          </div>
          <div class="dashboard-card-label">会话总数</div>
          <div class="dashboard-card-value">{{ formatNumber(stats.sessions) }}</div>
          <div class="dashboard-card-note">
            近 24h 活跃 {{ formatNumber(stats.sessions_active_24h) }} · 最近活动
            {{ formatShortTime(stats.last_activity_at) || '暂无' }}
          </div>
        </div>
        <div class="dashboard-card dashboard-overview-card">
          <div class="dashboard-card-icon">
            <v-icon size="18">mdi-forum-outline</v-icon>
          </div>
          <div class="dashboard-card-label">消息总数</div>
          <div class="dashboard-card-value">{{ formatNumber(stats.messages_total) }}</div>
          <div class="dashboard-card-note">
            近 24h {{ formatNumber(stats.messages_24h) }} 条 · 回复
            {{ formatNumber(stats.assistant_messages_24h) }} 条
          </div>
        </div>
        <div class="dashboard-card dashboard-overview-card">
          <div class="dashboard-card-icon">
            <v-icon size="18">mdi-timer-outline</v-icon>
          </div>
          <div class="dashboard-card-label">平均首字 (TTFT)</div>
          <div class="dashboard-card-value">{{ formatMs(stats.usage?.avg_ttft_ms) }}</div>
          <div class="dashboard-card-note">近 24h {{ formatMs(stats.usage_24h?.avg_ttft_ms) }}</div>
        </div>
        <div class="dashboard-card dashboard-overview-card">
          <div class="dashboard-card-icon">
            <v-icon size="18">mdi-chart-timeline-variant</v-icon>
          </div>
          <div class="dashboard-card-label">平均总耗时</div>
          <div class="dashboard-card-value">{{ formatMs(stats.usage?.avg_duration_ms) }}</div>
          <div class="dashboard-card-note">近 24h {{ formatMs(stats.usage_24h?.avg_duration_ms) }}</div>
        </div>
        <div class="dashboard-card dashboard-overview-card">
          <div class="dashboard-card-icon dashboard-card-icon--error">
            <v-icon size="18">mdi-alert-octagon-outline</v-icon>
          </div>
          <div class="dashboard-card-label">近 24h 错误</div>
          <div class="dashboard-card-value">{{ formatNumber(stats.errors_24h) }}</div>
          <div class="dashboard-card-note">
            请求 {{ formatNumber(stats.usage_24h?.requests) }} 次 · 错误率
            {{ errorRate24h.toFixed(1) }}%
          </div>
        </div>
      </div>

      <div class="dashboard-card runtime-card">
        <div class="dashboard-section-head" style="margin-bottom: 14px">
          <div>
            <div class="dashboard-section-title">运行概览</div>
            <div class="dashboard-section-subtitle">服务运行时长、模型、MCP、知识库与自动化任务</div>
          </div>
        </div>
        <div class="runtime-grid">
          <div class="runtime-item">
            <div class="runtime-item-label">运行时长</div>
            <div class="runtime-item-value">{{ formatUptime(stats.runtime?.uptime_seconds) }}</div>
            <div class="runtime-item-note">Alice Agent v{{ stats.runtime?.version || '-' }}</div>
          </div>
          <div class="runtime-item">
            <div class="runtime-item-label">默认模型</div>
            <div class="runtime-item-value runtime-item-value--mono" :title="stats.providers?.default_model">
              {{ stats.providers?.default_model || '未配置' }}
            </div>
            <div class="runtime-item-note">
              {{ stats.providers?.chat_models || 0 }} 个对话模型 · {{ stats.providers?.sources || 0 }}
              个供应商来源
            </div>
          </div>
          <div class="runtime-item">
            <div class="runtime-item-label">模型熔断状态</div>
            <div class="runtime-item-value" :class="{ 'text-error': (stats.providers?.circuit_open || 0) > 0 }">
              {{ (stats.providers?.circuit_open || 0) > 0 ? '熔断中' : '正常' }}
            </div>
            <div class="runtime-item-note">
              熔断 {{ stats.providers?.circuit_open || 0 }} · 半开 {{ stats.providers?.circuit_half_open || 0 }}
              · 启用模型 {{ stats.providers?.models_total || 0 }}
            </div>
          </div>
          <div class="runtime-item">
            <div class="runtime-item-label">MCP 服务</div>
            <div class="runtime-item-value">
              {{ stats.mcp?.ready || 0 }} / {{ stats.mcp?.total || 0 }}
            </div>
            <div class="runtime-item-note">已连接 / 配置 · 异常 {{ stats.mcp?.error || 0 }}</div>
          </div>
          <div class="runtime-item">
            <div class="runtime-item-label">知识库</div>
            <div class="runtime-item-value">
              {{ stats.knowledge?.builtin || 0 }} 内置 · {{ stats.knowledge?.external || 0 }} 外部
            </div>
            <div class="runtime-item-note">
              {{ formatNumber(stats.knowledge?.documents) }} 文档 · {{ formatNumber(stats.knowledge?.chunks) }} 分块
            </div>
          </div>
          <div class="runtime-item">
            <div class="runtime-item-label">定时任务</div>
            <div class="runtime-item-value">
              {{ stats.cron?.enabled || 0 }} / {{ stats.cron?.total || 0 }}
            </div>
            <div class="runtime-item-note">下次执行 {{ formatShortTime(stats.cron?.next_run_at) || '暂无' }}</div>
          </div>
          <div class="runtime-item">
            <div class="runtime-item-label">长期记忆</div>
            <div class="runtime-item-value">{{ stats.memory?.active || 0 }}</div>
            <div class="runtime-item-note">
              生效 / 共 {{ stats.memory?.total || 0 }} · 待审批 {{ stats.memory?.pending || 0 }}
            </div>
          </div>
          <div class="runtime-item">
            <div class="runtime-item-label">Skills</div>
            <div class="runtime-item-value">{{ stats.skills_count || 0 }}</div>
            <div class="runtime-item-note">已发现的可用技能</div>
          </div>
        </div>
      </div>

      <div class="dashboard-card trend-card">
        <div class="dashboard-section-head" style="margin-bottom: 14px">
          <div>
            <div class="dashboard-section-title">运行趋势</div>
            <div class="dashboard-section-subtitle">过去 {{ trendHours }} 小时分布 · 点击图表查看详情</div>
          </div>
          <div class="trend-range-btns">
            <v-btn
              v-for="opt in trendRanges"
              :key="opt.hours"
              size="x-small"
              :variant="trendHours === opt.hours ? 'flat' : 'tonal'"
              :color="trendHours === opt.hours ? 'primary' : undefined"
              @click="switchTrendRange(opt.hours)"
            >
              {{ opt.label }}
            </v-btn>
          </div>
        </div>
        <div class="trend-grid">
          <button
            v-for="metric in trendMetrics"
            :key="metric.label"
            type="button"
            class="trend-item trend-item--clickable"
            title="点击查看详情"
            @click="openTrendDetail(metric.key)"
          >
            <div class="trend-item-head">
              <span class="trend-label">{{ metric.label }}</span>
              <span class="trend-value mono">{{ metric.display }}</span>
            </div>
            <TrendSparkline :values="metric.values" :color="metric.color" />
            <span class="trend-open-hint">查看详情</span>
          </button>
        </div>
      </div>

      <div class="dashboard-split-grid">
        <div class="dashboard-main-column">
          <div class="dashboard-card" style="padding: 22px">
            <div class="dashboard-section-head">
              <div>
                <div class="dashboard-section-title">机器人状态</div>
                <div class="dashboard-section-subtitle">当前托管的所有 Adapter 实例</div>
              </div>
              <v-btn size="small" variant="tonal" to="/bots">管理机器人</v-btn>
            </div>
            <v-table density="comfortable">
              <thead>
                <tr>
                  <th>机器人</th>
                  <th>类型</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="bot in bots" :key="bot.id">
                  <td>
                    <div class="d-flex align-center ga-2">
                      <AdapterLogo :type="bot.type" :size="26" />
                      <div>
                        <div class="font-weight-medium">{{ bot.name }}</div>
                        <div class="text-caption muted mono">{{ bot.id }}</div>
                      </div>
                    </div>
                  </td>
                  <td class="mono muted">{{ bot.type }}</td>
                  <td>
                    <v-chip size="small" :color="botStateColor(bot.status?.state)" variant="tonal">
                      <v-icon size="12" start>{{ botStateIcon(bot.status?.state) }}</v-icon>
                      {{ botStateLabel(bot.status?.state) }}
                    </v-chip>
                  </td>
                </tr>
                <tr v-if="!bots.length">
                  <td colspan="3" class="text-center muted py-8">
                    还没有机器人，去「机器人」页面创建一个
                  </td>
                </tr>
              </tbody>
            </v-table>
          </div>

          <div class="dashboard-card" style="padding: 22px">
            <div class="dashboard-section-head" style="margin-bottom: 4px">
              <div>
                <div class="dashboard-section-title">最近会话</div>
                <div class="dashboard-section-subtitle">按最近更新时间排序</div>
              </div>
              <v-btn size="small" variant="text" to="/sessions">查看全部</v-btn>
            </div>
            <div v-if="stats.recent_sessions?.length" class="recent-session-list">
              <div v-for="session in stats.recent_sessions" :key="session.id" class="recent-session-row">
                <div class="recent-session-main">
                  <div class="recent-session-title">
                    {{ session.alias || session.title || session.umo }}
                  </div>
                  <div
                    class="recent-session-sub"
                    :title="session.last_user_message || ''"
                  >
                    {{ session.last_user_message || '暂无用户消息' }}
                  </div>
                </div>
                <div class="recent-session-time">{{ formatShortTime(session.updated_at) }}</div>
              </div>
            </div>
            <div v-else class="text-caption muted py-6 text-center">暂无会话</div>
          </div>
        </div>

        <div class="dashboard-side-column">
          <div class="dashboard-card" style="padding: 22px">
            <div class="dashboard-section-head" style="margin-bottom: 12px">
              <div>
                <div class="dashboard-section-title">实时动态</div>
                <div class="dashboard-section-subtitle">日志、状态、消息与流式发送事件</div>
              </div>
              <v-chip size="small" :color="connected ? 'success' : 'default'" variant="tonal">
                {{ connected ? 'SSE 已连接' : '未连接' }}
              </v-chip>
            </div>
            <div class="event-feed mono">
              <div v-for="(item, idx) in events" :key="idx" class="event-line">
                <span class="event-time">{{ item.time }}</span>
                <v-chip size="x-small" variant="tonal" :color="topicColor(item.topic)">
                  {{ topicLabel(item.topic) }}
                </v-chip>
                <span class="event-text">{{ item.text }}</span>
              </div>
              <div v-if="!events.length" class="muted text-caption py-6 text-center">暂无事件</div>
            </div>
          </div>

          <div class="dashboard-card" style="padding: 22px">
            <div class="d-flex align-center justify-space-between ga-2">
              <div class="dashboard-section-title" style="font-size: 16px">Token 用量</div>
              <v-btn size="small" variant="text" @click="openUsageDialog">查看明细</v-btn>
            </div>
            <div class="dashboard-meta-list" style="margin-top: 12px; padding-top: 0; border-top: 0">
              <div class="dashboard-meta-row">
                <span>总 Tokens</span>
                <span class="mono">{{ formatNumber(totalTokens) }}</span>
              </div>
              <div class="dashboard-meta-row">
                <span>Prompt Tokens</span>
                <span class="mono">{{ formatNumber(stats.usage?.prompt_tokens) }}</span>
              </div>
              <div class="dashboard-meta-row">
                <span>Completion Tokens</span>
                <span class="mono">{{ formatNumber(stats.usage?.completion_tokens) }}</span>
              </div>
              <div class="dashboard-meta-row">
                <span>请求数 / 近 24h</span>
                <span class="mono">
                  {{ formatNumber(stats.usage?.requests) }} / {{ formatNumber(stats.usage_24h?.requests) }}
                </span>
              </div>
              <div class="dashboard-meta-row">
                <span>近 24h Tokens</span>
                <span class="mono">{{ formatNumber(tokens24h) }}</span>
              </div>
            </div>
          </div>

          <div class="dashboard-card" style="padding: 22px">
            <div class="dashboard-section-title" style="font-size: 16px">模型用量</div>
            <div v-if="stats.models?.length" class="model-usage-list">
              <div v-for="model in stats.models" :key="model.model" class="model-usage-row">
                <div class="model-usage-main">
                  <div class="model-usage-name mono">{{ model.model }}</div>
                  <div class="text-caption muted">
                    请求 {{ formatNumber(model.requests) }} · 平均 {{ formatMs(model.avg_duration_ms) }}
                  </div>
                </div>
                <div class="model-usage-tokens">
                  <div class="mono font-weight-medium">{{ formatNumber(model.tokens) }}</div>
                  <div class="text-caption muted">tokens</div>
                </div>
              </div>
            </div>
            <div v-else class="text-caption muted py-4 text-center">暂无模型调用记录</div>
          </div>
        </div>
      </div>
    </div>

    <v-dialog v-model="usageDialog" max-width="980">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-start ga-4 mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">Token 用量明细</div>
            <div class="page-subtitle" style="margin-top: 4px">
              按时间周期查看 Token 使用分布，以及按会话和模型的消耗情况
            </div>
          </div>
          <v-btn icon variant="text" size="small" @click="usageDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>

        <div class="d-flex align-center justify-space-between ga-3 flex-wrap mb-4">
          <div class="trend-range-btns">
            <v-btn
              v-for="opt in usageRanges"
              :key="opt.hours"
              size="small"
              :variant="usageHours === opt.hours ? 'flat' : 'tonal'"
              :color="usageHours === opt.hours ? 'primary' : undefined"
              @click="switchUsageRange(opt.hours)"
            >
              {{ opt.label }}
            </v-btn>
          </div>
          <div class="d-flex align-center ga-3 flex-wrap">
            <div class="text-caption muted">
              {{ usageRangeLabel }}
            </div>
            <v-btn
              size="small"
              variant="tonal"
              prepend-icon="mdi-download-outline"
              :href="`/api/v1/stats/usage/export?hours=${usageHours}&format=csv`"
              download
            >
              导出 CSV
            </v-btn>
            <v-btn
              size="small"
              variant="tonal"
              prepend-icon="mdi-code-json"
              :href="`/api/v1/stats/usage/export?hours=${usageHours}&format=json`"
              download
            >
              导出 JSON
            </v-btn>
          </div>
        </div>

        <v-alert v-if="usageError" type="error" variant="tonal" density="compact" class="mb-4">
          {{ usageError }}
        </v-alert>

        <v-skeleton-loader v-if="usageLoading && !usageDetails" type="article" />

        <template v-else-if="usageDetails">
          <div class="usage-summary-grid">
            <div class="usage-summary-item">
              <div class="usage-summary-label">请求数</div>
              <div class="usage-summary-value">{{ formatNumber(usageDetails.summary.requests) }}</div>
              <div class="usage-summary-note">
                涉及 {{ formatNumber(usageDetails.summary.sessions) }} 个会话
              </div>
            </div>
            <div class="usage-summary-item">
              <div class="usage-summary-label">总 Tokens</div>
              <div class="usage-summary-value">
                {{ formatNumber(usageDetails.summary.total_tokens) }}
              </div>
              <div class="usage-summary-note">Prompt + Completion</div>
            </div>
            <div class="usage-summary-item">
              <div class="usage-summary-label">Prompt Tokens</div>
              <div class="usage-summary-value">
                {{ formatNumber(usageDetails.summary.prompt_tokens) }}
              </div>
              <div class="usage-summary-note">输入上下文消耗</div>
            </div>
            <div class="usage-summary-item">
              <div class="usage-summary-label">Completion Tokens</div>
              <div class="usage-summary-value">
                {{ formatNumber(usageDetails.summary.completion_tokens) }}
              </div>
              <div class="usage-summary-note">模型输出消耗</div>
            </div>
            <div class="usage-summary-item">
              <div class="usage-summary-label">平均首字 (TTFT)</div>
              <div class="usage-summary-value">
                {{ formatMs(usageDetails.summary.avg_ttft_ms) }}
              </div>
              <div class="usage-summary-note">首 token 延迟</div>
            </div>
            <div class="usage-summary-item">
              <div class="usage-summary-label">平均总耗时</div>
              <div class="usage-summary-value">
                {{ formatMs(usageDetails.summary.avg_duration_ms) }}
              </div>
              <div class="usage-summary-note">单轮完整回复</div>
            </div>
          </div>

          <div class="usage-section">
            <div class="dashboard-section-title" style="font-size: 15px">Token 使用分布</div>
            <div class="dashboard-section-subtitle mb-2">悬停查看各时间点 Token 消耗</div>
            <TrendDetailChart
              :values="usageChartValues"
              :labels="usageChartLabels"
              color="rgb(var(--v-theme-primary))"
              integer
              :format-value="formatUsageChartValue"
            />
          </div>

          <div class="usage-columns">
            <div class="usage-section" style="margin-bottom: 0">
              <div class="d-flex align-center justify-space-between ga-2 mb-2">
                <div>
                  <div class="dashboard-section-title" style="font-size: 15px">按会话统计</div>
                  <div class="dashboard-section-subtitle">按 Token 消耗排序</div>
                </div>
              </div>
              <div v-if="usageDetails.sessions.length" class="usage-session-list">
                <div v-for="session in usageDetails.sessions" :key="session.session_id" class="usage-session-row">
                  <div class="usage-session-main">
                    <div class="usage-session-title" :title="session.display_name || session.umo">
                      {{ session.display_name || session.title || session.umo || session.session_id }}
                    </div>
                    <div class="usage-session-sub">
                      {{ session.platform || '-' }} · {{ formatNumber(session.requests) }} 次请求 · 平均
                      {{ formatMs(session.avg_duration_ms) }}
                    </div>
                  </div>
                  <div class="usage-session-tokens">
                    <div class="mono font-weight-medium">{{ formatNumber(session.total_tokens) }}</div>
                    <div class="text-caption muted">
                      P {{ formatNumber(session.prompt_tokens) }} · C
                      {{ formatNumber(session.completion_tokens) }}
                    </div>
                  </div>
                </div>
              </div>
              <div v-else class="text-caption muted py-6 text-center">该时间周期暂无会话用量</div>
            </div>

            <div class="usage-section" style="margin-bottom: 0">
              <div class="dashboard-section-title" style="font-size: 15px">按模型统计</div>
              <div class="dashboard-section-subtitle mb-2">该时间周期内的模型消耗</div>
              <div v-if="usageDetails.models.length" class="model-usage-list" style="margin-top: 0">
                <div v-for="model in usageDetails.models" :key="model.model" class="model-usage-row">
                  <div class="model-usage-main">
                    <div class="model-usage-name mono" :title="model.model">{{ model.model }}</div>
                    <div class="text-caption muted">
                      请求 {{ formatNumber(model.requests) }} · 平均
                      {{ formatMs(model.avg_duration_ms) }}
                    </div>
                  </div>
                  <div class="model-usage-tokens">
                    <div class="mono font-weight-medium">{{ formatNumber(model.tokens) }}</div>
                    <div class="text-caption muted">tokens</div>
                  </div>
                </div>
              </div>
              <div v-else class="text-caption muted py-6 text-center">该时间周期暂无模型用量</div>
            </div>
          </div>
        </template>
      </v-card>
    </v-dialog>

    <v-dialog v-model="trendDialog" max-width="920">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-start ga-4 mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">{{ selectedTrendMetric?.label || '趋势详情' }}</div>
            <div class="page-subtitle" style="margin-top: 4px">
              过去 {{ trendHours }} 小时 · 峰值 {{ selectedTrendPeak }} · 平均 {{ selectedTrendAverage }}
              · 共 {{ selectedTrendMetric?.values.length || 0 }} 个时间点
            </div>
          </div>
          <v-btn icon variant="text" size="small" @click="trendDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <TrendDetailChart
          v-if="selectedTrendMetric"
          :values="selectedTrendMetric.values"
          :labels="trendLabels"
          :color="selectedTrendMetric.color"
          :integer="selectedTrendMetric.integer"
          :format-value="selectedTrendMetric.format"
        />
        <div class="field-hint mt-3">悬停图中任意时间点可查看具体数值与时间</div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { apiGet } from '@/api/client'
import AdapterLogo from '@/components/common/AdapterLogo.vue'
import TrendDetailChart from '@/components/common/TrendDetailChart.vue'
import TrendSparkline from '@/components/common/TrendSparkline.vue'
import { formatTimeOnly } from '@/utils/time'
import { formatGroupedNumber } from '@/utils/number'
import { useUiStore } from '@/stores/ui'
import { botStateColor, botStateIcon, botStateLabel } from '@/utils/status'

interface BotStatus {
  id: string
  name: string
  type: string
  status?: { state?: string }
}

interface TrendBucket {
  start: number
  end: number
  requests: number
  avg_ttft_ms: number
  avg_duration_ms: number
  prompt_tokens: number
  completion_tokens: number
  errors: number
}

interface UsageSummary {
  requests?: number
  avg_ttft_ms?: number
  avg_duration_ms?: number
  prompt_tokens?: number
  completion_tokens?: number
}

interface ModelUsage {
  model: string
  requests: number
  tokens: number
  avg_ttft_ms: number
  avg_duration_ms: number
}

interface RecentSession {
  id: string
  umo: string
  platform: string
  adapter_id: string
  title: string
  alias?: string
  display_name?: string
  last_user_message?: string
  created_at: number
  updated_at: number
}

interface UsageSummaryDetail {
  requests: number
  sessions: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  avg_ttft_ms: number
  avg_duration_ms: number
}

interface UsageModelDetail {
  model: string
  requests: number
  prompt_tokens: number
  completion_tokens: number
  tokens: number
  avg_ttft_ms: number
  avg_duration_ms: number
}

interface UsageSessionDetail {
  session_id: string
  title: string
  umo: string
  platform: string
  adapter_id: string
  alias?: string
  display_name?: string
  requests: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  avg_ttft_ms: number
  avg_duration_ms: number
  last_used_at: number
}

interface UsageDetails {
  hours: number
  since?: number
  until?: number
  summary: UsageSummaryDetail
  models: UsageModelDetail[]
  sessions: UsageSessionDetail[]
  buckets: Array<{
    start: number
    end: number
    requests: number
    prompt_tokens: number
    completion_tokens: number
    avg_ttft_ms: number
    avg_duration_ms: number
  }>
}

interface OverviewStats {
  bots_online: number
  bots_total: number
  bots_connecting: number
  bots_error: number
  bots_stopped: number
  sessions: number
  sessions_active_24h: number
  messages_total: number
  messages_24h: number
  assistant_messages_24h: number
  errors_24h: number
  last_activity_at: number
  usage: UsageSummary
  usage_24h: UsageSummary
  models: ModelUsage[]
  recent_sessions: RecentSession[]
  providers: {
    sources: number
    models_total: number
    chat_models: number
    default_model: string
    circuit_open: number
    circuit_half_open: number
  }
  mcp: { total: number; ready: number; error: number }
  knowledge: { builtin: number; external: number; documents: number; chunks: number }
  cron: { total: number; enabled: number; next_run_at?: number | null }
  memory: { total: number; active: number; pending: number }
  skills_count: number
  runtime: {
    version: string
    started_at: number
    uptime_seconds: number
    server_time: number
  }
}

function emptyStats(): OverviewStats {
  return {
    bots_online: 0,
    bots_total: 0,
    bots_connecting: 0,
    bots_error: 0,
    bots_stopped: 0,
    sessions: 0,
    sessions_active_24h: 0,
    messages_total: 0,
    messages_24h: 0,
    assistant_messages_24h: 0,
    errors_24h: 0,
    last_activity_at: 0,
    usage: {},
    usage_24h: {},
    models: [],
    recent_sessions: [],
    providers: {
      sources: 0,
      models_total: 0,
      chat_models: 0,
      default_model: '',
      circuit_open: 0,
      circuit_half_open: 0,
    },
    mcp: { total: 0, ready: 0, error: 0 },
    knowledge: { builtin: 0, external: 0, documents: 0, chunks: 0 },
    cron: { total: 0, enabled: 0, next_run_at: null },
    memory: { total: 0, active: 0, pending: 0 },
    skills_count: 0,
    runtime: {
      version: '',
      started_at: 0,
      uptime_seconds: 0,
      server_time: 0,
    },
  }
}

const ui = useUiStore()
const loading = ref(false)
const error = ref('')
const lastRefresh = ref('')
const bots = ref<BotStatus[]>([])
const stats = reactive<OverviewStats>(emptyStats())
const events = ref<Array<{ time: string; topic: string; text: string }>>([])
const connected = ref(false)
const trendHours = ref(24)
const trends = ref<TrendBucket[]>([])
const trendDialog = ref(false)
const selectedTrendKey = ref('requests')
const usageDialog = ref(false)
const usageHours = ref(24)
const usageLoading = ref(false)
const usageError = ref('')
const usageDetails = ref<UsageDetails | null>(null)
const usageRanges = [
  { label: '24 小时', hours: 24 },
  { label: '7 天', hours: 168 },
  { label: '30 天', hours: 720 },
]
let usageLoadInFlight = false
const trendRanges = [
  { label: '24 小时', hours: 24 },
  { label: '3 天', hours: 72 },
  { label: '7 天', hours: 168 },
]
let source: EventSource | null = null
let refreshTimer: number | undefined
let refreshDebounce: number | undefined
let loadInFlight = false

const botSummary = computed(() => {
  const parts: string[] = []
  if (stats.bots_connecting) parts.push(`连接中 ${stats.bots_connecting}`)
  if (stats.bots_error) parts.push(`异常 ${stats.bots_error}`)
  if (stats.bots_stopped) parts.push(`停止 ${stats.bots_stopped}`)
  return parts.length ? parts.join(' · ') : '全部在线'
})

const totalTokens = computed(
  () => Number(stats.usage?.prompt_tokens || 0) + Number(stats.usage?.completion_tokens || 0),
)

const tokens24h = computed(
  () =>
    Number(stats.usage_24h?.prompt_tokens || 0) +
    Number(stats.usage_24h?.completion_tokens || 0),
)

const errorRate24h = computed(() => {
  const requests = Number(stats.usage_24h?.requests || 0)
  return requests ? (Number(stats.errors_24h || 0) / requests) * 100 : 0
})

function formatMetricValue(key: string, value: number) {
  if (key === 'avg_ttft_ms' || key === 'avg_duration_ms') return formatMs(value)
  return `${formatNumber(Math.round(value))} 次`
}

const trendMetrics = computed(() => {
  const buckets = trends.value
  const totalRequests = buckets.reduce((sum, b) => sum + (b.requests || 0), 0)
  const totalErrors = buckets.reduce((sum, b) => sum + (b.errors || 0), 0)
  const errorRate = totalRequests ? (totalErrors / totalRequests) * 100 : 0
  const peakTtft = Math.max(0, ...buckets.map((b) => b.avg_ttft_ms || 0))
  const peakDuration = Math.max(0, ...buckets.map((b) => b.avg_duration_ms || 0))
  return [
    {
      key: 'requests',
      label: '请求量',
      display: `${formatNumber(totalRequests)} 次`,
      values: buckets.map((b) => b.requests || 0),
      color: 'rgb(var(--v-theme-primary))',
      integer: true,
      format: (value: number) => formatMetricValue('requests', value),
    },
    {
      key: 'avg_ttft_ms',
      label: '平均 TTFT（峰值桶）',
      display: formatMs(peakTtft),
      values: buckets.map((b) => b.avg_ttft_ms || 0),
      color: 'rgb(var(--v-theme-warning))',
      integer: false,
      format: (value: number) => formatMetricValue('avg_ttft_ms', value),
    },
    {
      key: 'avg_duration_ms',
      label: '平均耗时（峰值桶）',
      display: formatMs(peakDuration),
      values: buckets.map((b) => b.avg_duration_ms || 0),
      color: 'rgb(var(--v-theme-info))',
      integer: false,
      format: (value: number) => formatMetricValue('avg_duration_ms', value),
    },
    {
      key: 'errors',
      label: '错误数',
      display: `${formatNumber(totalErrors)} 次 · ${errorRate.toFixed(1)}%`,
      values: buckets.map((b) => b.errors || 0),
      color: 'rgb(var(--v-theme-error))',
      integer: true,
      format: (value: number) => formatMetricValue('errors', value),
    },
  ]
})

const selectedTrendMetric = computed(
  () => trendMetrics.value.find((metric) => metric.key === selectedTrendKey.value) || null,
)

const trendLabels = computed(() =>
  trends.value.map((bucket) => formatShortTime(bucket.start)),
)

const selectedTrendPeak = computed(() => {
  const metric = selectedTrendMetric.value
  if (!metric) return '-'
  return metric.format(Math.max(0, ...metric.values))
})

const selectedTrendAverage = computed(() => {
  const metric = selectedTrendMetric.value
  if (!metric || !metric.values.length) return '-'
  const total = metric.values.reduce((sum, value) => sum + value, 0)
  return metric.format(total / metric.values.length)
})

const usageChartValues = computed(() =>
  (usageDetails.value?.buckets || []).map(
    (bucket) => Number(bucket.prompt_tokens || 0) + Number(bucket.completion_tokens || 0),
  ),
)
const usageChartLabels = computed(() =>
  (usageDetails.value?.buckets || []).map((bucket) => formatShortTime(bucket.start)),
)
const usageRangeLabel = computed(() => {
  const details = usageDetails.value
  if (!details?.since || !details?.until) return ''
  return `${formatShortTime(details.since)} 至 ${formatShortTime(details.until)}`
})

function topicLabel(topic: string) {
  return (
    {
      log: '日志',
      bot: '机器人',
      stream: '流式',
      session: '消息',
      dialog: '对话',
      card: '卡片',
      error: '错误',
      config: '配置',
    }[topic] || topic
  )
}

function topicColor(topic: string) {
  if (topic === 'log') return 'primary'
  if (topic === 'bot') return 'success'
  if (topic === 'stream') return 'info'
  if (topic === 'error') return 'error'
  if (topic === 'dialog') return 'secondary'
  return 'secondary'
}

function formatMs(value?: number | null) {
  if (!value) return '0 ms'
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`
}

function formatNumber(value?: number | null) {
  return formatGroupedNumber(value, ui.numberGrouping)
}

function formatShortTime(ts?: number | null) {
  if (!ts) return ''
  const date = new Date(ts * 1000)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function formatUptime(seconds?: number | null) {
  const total = Math.max(0, Math.floor(Number(seconds || 0)))
  if (total < 60) return `${total} 秒`
  const days = Math.floor(total / 86400)
  const hours = Math.floor((total % 86400) / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  if (days) return `${days} 天 ${hours} 小时`
  if (hours) return `${hours} 小时 ${minutes} 分`
  return `${minutes} 分钟`
}

async function load(silent = false) {
  if (loadInFlight) return
  loadInFlight = true
  if (!silent) loading.value = true
  try {
    const [statsRes, botsRes, trendRes] = await Promise.all([
      apiGet<OverviewStats>('/stats/overview'),
      apiGet<BotStatus[]>('/bots'),
      apiGet<{ buckets: TrendBucket[] }>('/stats/trends', {
        hours: trendHours.value,
        buckets: 24,
      }),
    ])
    Object.assign(stats, statsRes)
    bots.value = botsRes
    trends.value = trendRes.buckets || []
    lastRefresh.value = formatTimeOnly(Date.now() / 1000)
    if (usageDialog.value) void loadUsageDetails(true)
    error.value = ''
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loadInFlight = false
    if (!silent) loading.value = false
  }
}

function scheduleRefresh(delay = 350) {
  if (refreshDebounce) window.clearTimeout(refreshDebounce)
  refreshDebounce = window.setTimeout(() => {
    refreshDebounce = undefined
    void load(true)
  }, delay)
}

async function switchTrendRange(hours: number) {
  trendHours.value = hours
  await load(false)
}

function openTrendDetail(key: string) {
  selectedTrendKey.value = key
  trendDialog.value = true
}

function formatUsageChartValue(value: number) {
  return formatNumber(Math.round(value))
}

async function loadUsageDetails(silent = false) {
  if (usageLoadInFlight) return
  usageLoadInFlight = true
  if (!silent) usageLoading.value = true
  usageError.value = ''
  try {
    usageDetails.value = await apiGet<UsageDetails>('/stats/usage', {
      hours: usageHours.value,
      buckets: 24,
      limit: 10,
    })
  } catch (err) {
    usageError.value = err instanceof Error ? err.message : String(err)
  } finally {
    usageLoadInFlight = false
    if (!silent) usageLoading.value = false
  }
}

function openUsageDialog() {
  usageDialog.value = true
  void loadUsageDetails(false)
}

async function switchUsageRange(hours: number) {
  usageHours.value = hours
  await loadUsageDetails(false)
}

function pushEvent(topic: string, text: string) {
  if (!text) return
  events.value.unshift({
    time: formatTimeOnly(Date.now() / 1000),
    topic,
    text,
  })
  if (events.value.length > 40) events.value.pop()
}

function connectSse() {
  source = new EventSource('/api/v1/stream/events')
  source.onopen = () => {
    connected.value = true
    scheduleRefresh(0)
  }
  source.onerror = () => {
    connected.value = false
  }
  source.onmessage = (msg) => {
    try {
      const payload = JSON.parse(msg.data)
      const topic = String(payload.topic || '')
      const data = payload.data || {}
      if (topic === 'log') {
        pushEvent('log', data.message || '')
      } else if (topic === 'bot_status') {
        const state = data.status?.state
        pushEvent('bot', `${data.bot_id}: ${botStateLabel(state)}`)
        scheduleRefresh()
      } else if (topic === 'stream_stats') {
        pushEvent('stream', `frames=${data.frames ?? 0} final=${data.final_sent ?? false}`)
        scheduleRefresh()
      } else if (topic === 'session_message') {
        const role = data.role === 'assistant' ? '助手' : '用户'
        pushEvent('session', `${role}消息 · ${String(data.session_id || '').slice(0, 16)}`)
        scheduleRefresh()
      } else if (topic === 'session_stream') {
        const type = String(data.type || '')
        if (type === 'start') pushEvent('dialog', '开始生成回复')
        else if (type === 'finished') pushEvent('dialog', '回复完成')
        else if (type === 'error') pushEvent('error', String(data.text || '生成失败'))
        if (type === 'start' || type === 'finished' || type === 'error') scheduleRefresh()
      } else if (topic === 'card_event') {
        pushEvent('card', String(data.event || data.action || '模板卡片事件'))
        scheduleRefresh()
      } else if (topic === 'config_changed') {
        if (data.section === 'display') void ui.loadDisplaySettings()
        scheduleRefresh()
      } else if (topic === 'heartbeat') {
        connected.value = true
      }
    } catch {
      // Ignore malformed heartbeats.
    }
  }
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') scheduleRefresh(0)
}

onMounted(async () => {
  await load(false)
  connectSse()
  refreshTimer = window.setInterval(() => {
    if (document.visibilityState === 'visible') void load(true)
  }, 5000)
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onUnmounted(() => {
  if (refreshTimer) window.clearInterval(refreshTimer)
  if (refreshDebounce) window.clearTimeout(refreshDebounce)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  source?.close()
})
</script>

<style scoped>
.dashboard-overview-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.dashboard-card-icon--error {
  color: rgb(var(--v-theme-error));
  background: rgba(var(--v-theme-error), 0.1);
}
.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: rgba(var(--v-theme-on-surface), 0.28);
}
.live-dot--on {
  background: rgb(var(--v-theme-success));
  box-shadow: 0 0 0 3px rgba(var(--v-theme-success), 0.16);
}
.runtime-card {
  padding: 22px;
  margin-bottom: 18px;
}
.runtime-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.runtime-item {
  padding: 14px 16px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
  background: rgba(var(--v-theme-on-surface), 0.02);
  min-width: 0;
}
.runtime-item-label {
  color: var(--alice-subtle);
  font-size: 11.5px;
}
.runtime-item-value {
  margin-top: 6px;
  font-size: 16px;
  font-weight: 650;
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.runtime-item-value--mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13.5px;
}
.runtime-item-note {
  margin-top: 4px;
  color: var(--alice-muted);
  font-size: 11.5px;
  line-height: 1.45;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.trend-card {
  padding: 22px;
  margin-bottom: 18px;
}
.trend-range-btns {
  display: flex;
  gap: 6px;
}
.trend-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}
.trend-item {
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
  background: rgba(var(--v-theme-on-surface), 0.02);
  min-width: 0;
}
.trend-item--clickable {
  display: block;
  width: 100%;
  text-align: left;
  font: inherit;
  color: inherit;
  cursor: pointer;
  transition:
    border-color 0.16s ease,
    background-color 0.16s ease,
    transform 0.16s ease;
}
.trend-item--clickable:hover {
  border-color: rgba(var(--v-theme-primary), 0.45);
  background: rgba(var(--v-theme-primary), 0.04);
  transform: translateY(-1px);
}
.trend-open-hint {
  display: block;
  margin-top: 4px;
  color: rgb(var(--v-theme-primary));
  font-size: 10.5px;
  opacity: 0;
  transition: opacity 0.16s ease;
}
.trend-item--clickable:hover .trend-open-hint {
  opacity: 0.9;
}
.trend-item-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}
.trend-label {
  color: var(--alice-subtle);
  font-size: 11.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.trend-value {
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
}
.dashboard-main-column {
  display: grid;
  gap: 20px;
  min-width: 0;
}
.recent-session-list {
  display: flex;
  flex-direction: column;
}
.recent-session-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 11px 0;
  border-bottom: 1px solid var(--alice-border);
}
.recent-session-row:last-child {
  border-bottom: 0;
}
.recent-session-main {
  min-width: 0;
}
.recent-session-title {
  font-size: 13.5px;
  font-weight: 550;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.recent-session-sub {
  margin-top: 3px;
  color: var(--alice-subtle);
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.recent-session-time {
  color: var(--alice-muted);
  font-size: 11.5px;
  white-space: nowrap;
  flex-shrink: 0;
}
.event-feed {
  max-height: 320px;
  overflow-y: auto;
  font-size: 12px;
}
.event-line {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 0;
  border-bottom: 1px solid var(--alice-border);
  line-height: 1.5;
}
.event-line:last-child {
  border-bottom: 0;
}
.event-time {
  color: var(--alice-subtle);
  white-space: nowrap;
  flex-shrink: 0;
}
.event-text {
  flex: 1;
  min-width: 0;
  word-break: break-word;
  color: rgba(var(--v-theme-on-surface), 0.78);
}
.model-usage-list {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
}
.model-usage-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 0;
  border-bottom: 1px solid var(--alice-border);
}
.model-usage-row:last-child {
  border-bottom: 0;
}
.model-usage-main {
  min-width: 0;
}
.model-usage-name {
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.model-usage-tokens {
  text-align: right;
  flex-shrink: 0;
}
.usage-summary-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}
.usage-summary-item {
  padding: 12px 14px;
  border: 1px solid var(--alice-border);
  border-radius: 14px;
  background: rgba(var(--v-theme-on-surface), 0.02);
  min-width: 0;
}
.usage-summary-label {
  color: var(--alice-subtle);
  font-size: 11.5px;
}
.usage-summary-value {
  margin-top: 5px;
  font-size: 19px;
  font-weight: 650;
  line-height: 1.25;
  overflow-wrap: anywhere;
}
.usage-summary-note {
  margin-top: 4px;
  color: var(--alice-muted);
  font-size: 11.5px;
}
.usage-section {
  margin-bottom: 20px;
  padding: 16px;
  border: 1px solid var(--alice-border);
  border-radius: 16px;
  background: rgba(var(--v-theme-on-surface), 0.015);
  min-width: 0;
}
.usage-columns {
  display: grid;
  grid-template-columns: 1.35fr 0.85fr;
  gap: 16px;
}
.usage-session-list {
  display: flex;
  flex-direction: column;
  max-height: 330px;
  overflow-y: auto;
}
.usage-session-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--alice-border);
}
.usage-session-row:last-child {
  border-bottom: 0;
}
.usage-session-main {
  min-width: 0;
}
.usage-session-title {
  font-size: 13px;
  font-weight: 550;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.usage-session-sub {
  margin-top: 3px;
  color: var(--alice-subtle);
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.usage-session-tokens {
  text-align: right;
  flex-shrink: 0;
  font-size: 12.5px;
}
@media (max-width: 1100px) {
  .usage-columns {
    grid-template-columns: 1fr;
  }
  .usage-summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .runtime-grid,
  .trend-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .dashboard-overview-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .runtime-grid,
  .trend-grid,
  .dashboard-overview-grid,
  .usage-summary-grid {
    grid-template-columns: 1fr;
  }
}
</style>
