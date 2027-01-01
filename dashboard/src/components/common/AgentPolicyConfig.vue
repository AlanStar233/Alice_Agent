<template>
  <div>
    <AgentScopeSelect
      v-model="policyScope"
      :items="policyScopeOptions"
      :loading="policyLoading"
      :hint="scopeHintText"
    />
    <ConfigSectionForm
      :key="`agent-policy-${sectionKey}-${policyScope}`"
      :section-key="sectionKey"
      :bot-id="selectedBotId"
      :endpoint="policyEndpoint"
      :field-suggestions="fieldSuggestions"
      :exclude-fields="excludeFields"
      :embedded="embedded"
      :hide-header="hideHeader"
      @saved="loadBots"
    >
      <template v-if="$slots.actions" #actions="slotProps">
        <slot name="actions" v-bind="slotProps" />
      </template>
    </ConfigSectionForm>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import AgentScopeSelect from '@/components/common/AgentScopeSelect.vue'
import ConfigSectionForm from '@/components/common/ConfigSectionForm.vue'

interface BotPolicy {
  id: string
  name: string
  type: string
  enable?: boolean
  has_override: boolean
}

interface PolicyScopeOption {
  title: string
  value: string
  subtitle?: string
}

const props = withDefaults(
  defineProps<{
    sectionKey: string
    scopeHint?: string
    fieldSuggestions?: Record<
      string,
      Array<string | { title: string; value: string; subtitle?: string }>
    >
    excludeFields?: string[]
    embedded?: boolean
    hideHeader?: boolean
  }>(),
  {
    scopeHint: '',
    fieldSuggestions: () => ({}),
    excludeFields: () => [],
    embedded: false,
    hideHeader: false,
  },
)

const GLOBAL_SCOPE = '__global__'
const bots = ref<BotPolicy[]>([])
const policyScope = ref(GLOBAL_SCOPE)
const policyLoading = ref(true)

const selectedBotId = computed(() =>
  policyScope.value === GLOBAL_SCOPE ? undefined : policyScope.value,
)
const policyEndpoint = computed(() =>
  selectedBotId.value
    ? `/bot-section-policies/${encodeURIComponent(props.sectionKey)}/${encodeURIComponent(selectedBotId.value)}`
    : undefined,
)
const scopeHintText = computed(
  () =>
    `选择「全局」设置所有 Agent 的默认策略；选择具体 Agent（机器人实例）可单独覆盖。${props.scopeHint}`,
)
const policyScopeOptions = computed<PolicyScopeOption[]>(() => [
  { title: '全局', value: GLOBAL_SCOPE, subtitle: '未单独配置的 Agent 使用此策略' },
  ...bots.value.map((bot) => ({
    title: bot.name || bot.id,
    value: bot.id,
    subtitle: `${bot.type} · ${bot.has_override ? '已独立配置' : '继承全局'}`,
  })),
])

async function loadBots() {
  policyLoading.value = true
  try {
    const res = await apiGet<{ bots?: BotPolicy[] }>(
      `/bot-section-policies/${encodeURIComponent(props.sectionKey)}`,
    )
    bots.value = res.bots || []
    if (
      policyScope.value !== GLOBAL_SCOPE &&
      !bots.value.some((bot) => bot.id === policyScope.value)
    ) {
      policyScope.value = GLOBAL_SCOPE
    }
  } catch {
    bots.value = []
  } finally {
    policyLoading.value = false
  }
}

onMounted(loadBots)
</script>

