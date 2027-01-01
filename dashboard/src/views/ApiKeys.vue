<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">开放接口</h2>
        <div class="page-subtitle">
          Open API 与 API Key 管理：为外部系统提供按 Scope 授权的对话、会话、项目与主动推送能力
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
        <v-btn color="primary" prepend-icon="mdi-key-plus" @click="openCreate">创建 API Key</v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <v-card class="section-card pa-5 mb-4">
      <div class="d-flex justify-space-between align-center mb-3">
        <div>
          <h3 class="text-h6 m-0">API Keys</h3>
          <div class="field-hint">Key 明文只在创建时显示一次；验证使用 `Authorization: Bearer ak_...` 或 `X-API-Key`</div>
        </div>
      </div>
      <v-table density="comfortable">
        <thead>
          <tr>
            <th>名称</th>
            <th>Key 前缀</th>
            <th>权限范围</th>
            <th>创建时间</th>
            <th>最近使用</th>
            <th>状态</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="key in keys" :key="key.id">
            <td class="font-weight-medium">{{ key.name }}</td>
            <td class="mono text-caption">{{ key.key_prefix }}…</td>
            <td>
              <v-chip
                v-for="scope in key.scopes"
                :key="scope"
                size="x-small"
                variant="tonal"
                color="primary"
                class="mr-1"
              >
                {{ scope === '*' ? '全部权限' : scope }}
              </v-chip>
            </td>
            <td class="text-caption">{{ formatDateTime(key.created_at) }}</td>
            <td class="text-caption">
              {{ key.last_used_at ? formatDateTime(key.last_used_at) : '从未使用' }}
            </td>
            <td>
              <v-chip
                size="small"
                :color="key.revoked_at ? 'error' : 'success'"
                variant="tonal"
              >
                {{ key.revoked_at ? '已吊销' : '有效' }}
              </v-chip>
            </td>
            <td class="text-right">
              <div class="table-actions">
                <v-btn
                  v-if="!key.revoked_at"
                  size="small"
                  variant="tonal"
                  color="warning"
                  prepend-icon="mdi-cancel"
                  @click="revokeKey(key)"
                >
                  吊销
                </v-btn>
                <v-btn
                  size="small"
                  variant="tonal"
                  color="error"
                  prepend-icon="mdi-delete-outline"
                  @click="deleteTarget = key"
                >
                  删除
                </v-btn>
              </div>
            </td>
          </tr>
          <tr v-if="!keys.length && !loading">
            <td colspan="7" class="text-center muted py-8">
              还没有 API Key，点击右上角创建
            </td>
          </tr>
        </tbody>
      </v-table>
    </v-card>

    <v-card class="section-card pa-5">
      <h3 class="text-h6 m-0 mb-1">Open API 使用说明</h3>
      <div class="field-hint mb-3">
        除 API Key 外，管理台登录 Cookie 也可调用 Open API 端点。流式响应为 SSE，每行 `data: {json}`。
      </div>
      <div class="api-doc-grid">
        <div class="api-doc-item">
          <div class="api-doc-title">对话（非流式）</div>
          <pre class="api-doc-code">curl -X POST http://localhost:6185/api/v1/open/chat \
  -H "Authorization: Bearer ak_your_key" \
  -H "Content-Type: application/json" \
  -d '{"message":"你好","session_id":"可选"}'</pre>
        </div>
        <div class="api-doc-item">
          <div class="api-doc-title">对话（SSE 流式）</div>
          <pre class="api-doc-code">curl -N -X POST http://localhost:6185/api/v1/open/chat \
  -H "Authorization: Bearer ak_your_key" \
  -H "Content-Type: application/json" \
  -d '{"message":"你好","stream":true}'</pre>
        </div>
        <div class="api-doc-item">
          <div class="api-doc-title">会话 / 项目</div>
          <pre class="api-doc-code">GET /api/v1/open/sessions?limit=50          # scope: sessions
GET /api/v1/open/sessions/{id}/messages      # scope: sessions
GET /api/v1/open/projects                    # scope: projects
POST /api/v1/open/push                       # scope: im</pre>
        </div>
        <div class="api-doc-item">
          <div class="api-doc-title">权限范围（Scopes）</div>
          <div class="text-caption muted api-scope-desc">
            chat：对话与流式输出；sessions：读取会话与消息；projects：读取项目与项目会话；
            im：主动推送；system：健康检查；*：全部权限。
          </div>
        </div>
      </div>
    </v-card>

    <!-- Create key -->
    <v-dialog v-model="dialog" max-width="560">
      <v-card class="pa-6">
        <div class="text-h6 mb-4">创建 API Key</div>
        <v-alert v-if="formError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ formError }}
        </v-alert>
        <v-text-field
          v-model="form.name"
          label="用途名称"
          variant="outlined"
          density="comfortable"
          hide-details
          class="mb-4"
        />
        <div class="text-subtitle-2 mb-2">权限范围</div>
        <div class="scope-grid">
          <v-checkbox
            v-for="scope in scopeMeta"
            :key="scope.value"
            v-model="form.scopes"
            :value="scope.value"
            :label="scope.label"
            :hint="scope.hint"
            persistent-hint
            density="compact"
            hide-details="auto"
            class="mb-3"
          />
        </div>
        <div class="d-flex justify-end ga-2 mt-2">
          <v-btn variant="text" @click="dialog = false">取消</v-btn>
          <v-btn color="primary" :loading="saving" @click="createKey">创建</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <!-- Created key -->
    <v-dialog v-model="createdDialog" max-width="640">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">API Key 已创建</div>
        <v-alert type="warning" variant="tonal" density="compact" class="mb-4">
          请立即复制保存，关闭后无法再次查看完整 Key。
        </v-alert>
        <div class="created-key-box mono">{{ createdKey }}</div>
        <div class="d-flex justify-end ga-2 mt-4">
          <v-btn variant="tonal" prepend-icon="mdi-content-copy" @click="copyKey">复制 Key</v-btn>
          <v-btn color="primary" @click="createdDialog = false">我已保存</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <!-- Delete confirm -->
    <v-dialog :model-value="Boolean(deleteTarget)" max-width="440">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">删除 API Key</div>
        <div class="text-body-2 muted mb-4">确认删除「{{ deleteTarget?.name }}」？删除后使用该 Key 的请求将立即失败。</div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="deleteTarget = null">取消</v-btn>
          <v-btn color="error" :loading="deleting" @click="removeKey">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPost } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { formatDateTime } from '@/utils/time'

interface ApiKey {
  id: string
  name: string
  key_prefix: string
  scopes: string[]
  created_by?: string
  created_at?: number
  last_used_at?: number
  revoked_at?: number | null
}

const ui = useUiStore()
const keys = ref<ApiKey[]>([])
const loading = ref(true)
const error = ref('')
const dialog = ref(false)
const saving = ref(false)
const formError = ref('')
const createdDialog = ref(false)
const createdKey = ref('')
const deleteTarget = ref<ApiKey | null>(null)
const deleting = ref(false)
const form = reactive<{ name: string; scopes: string[] }>({
  name: '',
  scopes: ['chat'],
})
const scopeMeta = [
  { value: 'chat', label: 'chat · 对话', hint: '调用 /open/chat 进行同步或 SSE 流式对话' },
  { value: 'sessions', label: 'sessions · 会话读取', hint: '读取会话列表与会话消息' },
  { value: 'projects', label: 'projects · 项目读取', hint: '读取项目与项目会话列表' },
  { value: 'im', label: 'im · 主动推送', hint: '调用 /open/push 主动发送消息' },
  { value: 'system', label: 'system · 系统信息', hint: '健康检查等系统只读能力' },
  { value: '*', label: '* · 全部权限', hint: '允许访问所有 Open API（建议慎用）' },
]

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await apiGet<{ keys: ApiKey[] }>('/api-keys')
    keys.value = res.keys || []
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.name = ''
  form.scopes = ['chat']
  formError.value = ''
  dialog.value = true
}

async function createKey() {
  saving.value = true
  formError.value = ''
  try {
    const res = await apiPost<ApiKey & { key: string }>('/api-keys', {
      name: form.name,
      scopes: form.scopes,
    })
    dialog.value = false
    createdKey.value = res.key
    createdDialog.value = true
    await load()
  } catch (err) {
    formError.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

async function copyKey() {
  try {
    await navigator.clipboard.writeText(createdKey.value)
    ui.notify('已复制 API Key')
  } catch {
    ui.notify('复制失败，请手动选择文本复制', 'warning')
  }
}

async function revokeKey(key: ApiKey) {
  try {
    await apiPost(`/api-keys/${encodeURIComponent(key.id)}/revoke`)
    ui.notify('API Key 已吊销')
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  }
}

async function removeKey() {
  if (!deleteTarget.value) return
  deleting.value = true
  try {
    await apiDelete(`/api-keys/${encodeURIComponent(deleteTarget.value.id)}`)
    deleteTarget.value = null
    ui.notify('API Key 已删除')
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
.api-doc-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.api-doc-item {
  border: 1px solid var(--alice-border);
  border-radius: 12px;
  padding: 12px 14px;
  background: rgba(var(--v-theme-on-surface), 0.02);
}
.api-doc-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 8px;
}
.api-doc-code {
  margin: 0;
  font-family: var(--alice-font-mono);
  font-size: 11.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  color: var(--alice-muted);
}
.api-scope-desc {
  line-height: 1.7;
}
.scope-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px 14px;
}
.created-key-box {
  padding: 12px 14px;
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), 0.05);
  border: 1px solid var(--alice-border);
  font-size: 12.5px;
  word-break: break-all;
}
@media (max-width: 800px) {
  .api-doc-grid,
  .scope-grid {
    grid-template-columns: 1fr;
  }
}
</style>
