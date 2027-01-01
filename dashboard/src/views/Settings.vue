<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">系统设置</h2>
        <div class="page-subtitle">服务监听、界面显示、日志级别与流式发送策略</div>
      </div>
    </div>
    <ConfigSectionForm section-key="server" />
    <ConfigSectionForm section-key="display" @saved="loadDisplaySettings" />
    <ConfigSectionForm section-key="streaming" />
    <AgentPolicyConfig
      section-key="tools"
      :field-suggestions="toolSuggestions"
      scope-hint="可为不同机器人实例配置工具白名单/黑名单、MCP 暴露方式、审批规则与受保护路径"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import AgentPolicyConfig from '@/components/common/AgentPolicyConfig.vue'
import ConfigSectionForm from '@/components/common/ConfigSectionForm.vue'
import { useUiStore } from '@/stores/ui'

type Suggestion = string | { title: string; value: string; subtitle?: string }

const pathSuggestions: Suggestion[] = [
  { value: '.env', title: '.env', subtitle: '环境变量密钥文件' },
  { value: '.env.*', title: '.env.*', subtitle: '环境变量密钥变体' },
  { value: 'data/config/**', title: 'data/config/**', subtitle: 'Alice 配置（含 Bot/供应商密钥）' },
  { value: 'data/alice.db*', title: 'data/alice.db*', subtitle: 'SQLite 会话与记忆数据库' },
  { value: 'data/backups/**', title: 'data/backups/**', subtitle: '历史数据备份' },
  { value: 'data/public/**', title: 'data/public/**', subtitle: '推送上传的公开展示文件' },
  { value: 'data/incoming/**', title: 'data/incoming/**', subtitle: '用户入站附件' },
  { value: '.venv/**', title: '.venv/**', subtitle: 'Python 虚拟环境' },
]

const ui = useUiStore()

function loadDisplaySettings() {
  void ui.loadDisplaySettings()
}

const toolSuggestions = ref<Record<string, Suggestion[]>>({
  allow: [],
  deny: [],
  require_approval: [],
  protected_paths: pathSuggestions,
})

onMounted(async () => {
  try {
    const res = await apiGet<{
      tools: Array<{ name: string; description?: string }>
    }>('/tools')
    const options: Suggestion[] = (res.tools || [])
      .map((tool) => ({
        title: tool.name,
        value: tool.name,
        subtitle: tool.description || '（无描述）',
      }))
      .sort((a, b) => String(a.title).localeCompare(String(b.title)))
    toolSuggestions.value = {
      ...toolSuggestions.value,
      allow: options,
      deny: options,
      require_approval: options,
    }
  } catch {
    // Suggestions are optional; plain input still works.
  }
})
</script>
