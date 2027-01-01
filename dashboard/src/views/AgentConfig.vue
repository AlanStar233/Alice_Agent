<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">Agent 配置</h2>
        <div class="page-subtitle">
          按机器人实例隔离配置 Agent 名称、System Prompt、默认模型、上下文文件、思考展示、工具步数与上下文压缩
        </div>
      </div>
    </div>

    <div class="agent-scope-row">
      <div class="property-info">
        <div class="property-name">配置范围</div>
        <div class="property-hint">
          选择机器人后，保存的 Agent 配置与上下文文件仅对该机器人生效；全局默认用于未单独配置的机器人及新建机器人初始化
        </div>
      </div>
      <div class="agent-scope-select">
        <v-select
          v-model="selectedScope"
          :items="scopeOptions"
          :loading="loadingBots"
          item-title="title"
          item-value="value"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
          hide-details
        >
          <template #item="{ props: itemProps, item }">
            <v-list-item
              v-bind="itemProps"
              :title="item.raw.title"
              :subtitle="item.raw.subtitle"
            />
          </template>
          <template #selection="{ item }">
            <span class="font-weight-medium">{{ item.raw.title }}</span>
          </template>
        </v-select>
      </div>
    </div>

    <ContextFilesPanel
      :key="`context-${selectedScope}`"
      :bot-id="selectedBotId"
      @changed="loadBots"
    />
    <ConfigSectionForm
      :key="`agent-${selectedScope}`"
      section-key="agent"
      :bot-id="selectedBotId"
      :field-suggestions="{ model_id: modelOptions }"
      @saved="loadBots"
    />

  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import ConfigSectionForm from '@/components/common/ConfigSectionForm.vue'
import ContextFilesPanel from '@/components/context/ContextFilesPanel.vue'

const GLOBAL_SCOPE = '__global__'

interface BotAgentSummary {
  id: string
  name: string
  type: string
  enable: boolean
  has_override: boolean
  agent_name: string
  model_id: string
  context_file_count: number
}

interface BotAgentListResponse {
  global: { name: string; model_id: string; context_file_count: number }
  bots: BotAgentSummary[]
}

interface ProviderListResponse {
  models?: Array<{ id: string; model?: string; enable?: boolean; model_type?: string }>
}

const bots = ref<BotAgentSummary[]>([])
const selectedScope = ref(GLOBAL_SCOPE)
const initialisedScope = ref(false)
const loadingBots = ref(true)
const modelOptions = ref<Array<{ title: string; value: string; subtitle?: string }>>([])

const selectedBotId = computed(() =>
  selectedScope.value === GLOBAL_SCOPE ? undefined : selectedScope.value,
)

const scopeOptions = computed(() => [
  {
    title: '全局默认',
    value: GLOBAL_SCOPE,
    subtitle: '未单独配置的机器人使用；同时管理可复用 Agent 与记忆设置',
  },
  ...bots.value.map((bot) => ({
    title: bot.name,
    value: bot.id,
    subtitle: `${bot.type} · ${bot.has_override ? '已独立配置' : '继承全局'} · ${bot.context_file_count} 个上下文文件`,
  })),
])

async function loadBots() {
  loadingBots.value = true
  try {
    const res = await apiGet<BotAgentListResponse>('/bot-agents')
    bots.value = res.bots || []
    if (!initialisedScope.value) {
      initialisedScope.value = true
      selectedScope.value = bots.value[0]?.id || GLOBAL_SCOPE
    } else if (
      selectedScope.value !== GLOBAL_SCOPE &&
      !bots.value.some((bot) => bot.id === selectedScope.value)
    ) {
      selectedScope.value = GLOBAL_SCOPE
    }
  } catch {
    // Keep the global scope usable even if the bot list fails to load.
  } finally {
    loadingBots.value = false
  }
}

async function loadModels() {
  try {
    const res = await apiGet<ProviderListResponse>('/providers')
    modelOptions.value = (res.models || [])
      .filter((model) => model.enable !== false && (!model.model_type || model.model_type === 'chat'))
      .map((model) => ({
        title: model.id,
        value: model.id,
        subtitle: model.model || '',
      }))
  } catch {
    modelOptions.value = []
  }
}

onMounted(() => {
  void loadBots()
  void loadModels()
})
</script>

<style scoped>
.agent-scope-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 16px 20px;
  margin-bottom: 20px;
  border: 1px solid var(--alice-border);
  border-radius: 18px;
  background: rgb(var(--v-theme-surface));
}
.agent-scope-row .property-info {
  max-width: 720px;
}
.agent-scope-select {
  width: 380px;
  flex-shrink: 0;
}
@media (max-width: 900px) {
  .agent-scope-row {
    flex-direction: column;
    align-items: stretch;
  }
  .agent-scope-select {
    width: 100%;
  }
}
</style>
