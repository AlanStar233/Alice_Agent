<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">工具</h2>
        <div class="page-subtitle">
          内置工具、Codemode 与 MCP 工具清单；MCP 支持延迟暴露，权限与路径保护在系统设置 → 工具权限配置
        </div>
      </div>
      <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
        刷新工具
      </v-btn>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" class="mb-4">{{ error }}</v-alert>

    <v-row class="mb-2">
      <v-col cols="12" sm="6" md="3">
        <v-card class="section-card pa-4">
          <div class="text-caption muted">工具总数</div>
          <div class="text-h4 mt-1">{{ tools.length }}</div>
        </v-card>
      </v-col>
      <v-col cols="12" sm="6" md="3">
        <v-card class="section-card pa-4">
          <div class="text-caption muted">Agent 可用</div>
          <div class="text-h4 mt-1">{{ availableCount }}</div>
        </v-card>
      </v-col>
      <v-col cols="12" sm="6" md="3">
        <v-card class="section-card pa-4">
          <div class="text-caption muted">内置工具</div>
          <div class="text-h4 mt-1">{{ builtinCount }}</div>
        </v-card>
      </v-col>
      <v-col cols="12" sm="6" md="3">
        <v-card class="section-card pa-4">
          <div class="text-caption muted">MCP 工具</div>
          <div class="text-h4 mt-1">{{ mcpCount }}</div>
        </v-card>
      </v-col>
    </v-row>

    <v-card class="section-card">
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>工具名称</th>
            <th>来源</th>
            <th>状态</th>
            <th>描述</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="tool in tools" :key="tool.name">
            <td class="mono">{{ tool.name }}</td>
            <td>
              <v-chip size="small" :color="tool.source === 'mcp' ? 'secondary' : 'primary'" variant="tonal">
                {{ tool.source === 'mcp' ? `MCP · ${tool.server_id || ''}` : '内置' }}
              </v-chip>
            </td>
            <td>
              <v-chip size="small" :color="tool.available ? 'success' : 'warning'" variant="tonal">
                {{ tool.available ? '可用' : '已禁用' }}
              </v-chip>
            </td>
            <td class="text-body-2 tool-desc">{{ tool.description || '（无描述）' }}</td>
            <td class="text-right">
              <div class="table-actions">
                <v-btn
                  size="small"
                  variant="tonal"
                  prepend-icon="mdi-code-json"
                  @click="openDetail(tool)"
                >
                  参数
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!tools.length">
            <td colspan="5" class="text-center muted py-8">
              当前没有可用工具。请检查内置工具权限或 MCP 服务连接状态。
            </td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <v-card v-if="mcpServers.length" class="section-card pa-5 mt-4">
      <div class="d-flex justify-space-between align-center mb-3">
        <h3 class="text-h6 m-0">MCP 服务概况</h3>
        <v-btn size="small" variant="text" to="/mcp">前往 MCP 管理</v-btn>
      </div>
      <v-table density="compact">
        <thead>
          <tr>
            <th>ID</th>
            <th>Transport</th>
            <th>状态</th>
            <th>工具数</th>
            <th>错误</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="server in mcpServers" :key="server.id">
            <td class="mono">{{ server.id }}</td>
            <td>{{ server.transport }}</td>
            <td>
              <v-chip size="small" :color="mcpStateColor(server.state)" variant="tonal">
                <v-icon size="12" start>{{ mcpStateIcon(server.state) }}</v-icon>
                {{ mcpStateLabel(server.state) }}
              </v-chip>
            </td>
            <td>{{ server.tools?.length || 0 }}</td>
            <td class="text-caption text-error">{{ server.error || '-' }}</td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <v-dialog v-model="detailDialog" max-width="720">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-2">
          <div class="text-h6 mono">{{ detailTool?.name }}</div>
          <v-btn variant="text" @click="detailDialog = false">关闭</v-btn>
        </div>
        <div class="text-body-2 mb-3">{{ detailTool?.description }}</div>
        <div class="text-caption muted mb-2">
          来源：{{ detailTool?.source }}
          <template v-if="detailTool?.server_id"> · Server: {{ detailTool.server_id }}</template>
        </div>
        <div class="text-subtitle-2 mb-1">参数 Schema</div>
        <pre class="schema-pre">{{ JSON.stringify(detailTool?.parameters, null, 2) }}</pre>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiGet } from '@/api/client'
import { mcpStateColor, mcpStateIcon, mcpStateLabel } from '@/utils/status'

interface ToolEntry {
  name: string
  description: string
  source: string
  server_id?: string
  available: boolean
  reason?: string
  parameters?: Record<string, any>
}

interface McpServerStatus {
  id: string
  transport: string
  state: string
  error?: string
  tools?: Array<{ name: string; description: string; full_name: string }>
}

const tools = ref<ToolEntry[]>([])
const mcpServers = ref<McpServerStatus[]>([])
const loading = ref(false)
const error = ref('')
const detailDialog = ref(false)
const detailTool = ref<ToolEntry | null>(null)

const availableCount = computed(() => tools.value.filter((t) => t.available).length)
const builtinCount = computed(() => tools.value.filter((t) => t.source === 'builtin').length)
const mcpCount = computed(() => tools.value.filter((t) => t.source === 'mcp').length)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await apiGet<{ tools: ToolEntry[]; mcp_servers: McpServerStatus[] }>('/tools')
    tools.value = res.tools
    mcpServers.value = res.mcp_servers
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function openDetail(tool: ToolEntry) {
  detailTool.value = tool
  detailDialog.value = true
}

onMounted(load)
</script>

<style scoped>
.tool-desc {
  white-space: pre-wrap;
  max-width: 560px;
}
.schema-pre {
  background: rgba(var(--v-theme-on-surface), 0.04);
  border-radius: 8px;
  padding: 12px;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 50vh;
  overflow-y: auto;
}
</style>
