<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">指令</h2>
        <div class="page-subtitle">
          IM 斜杠指令系统：命中后直接执行，不经过模型；支持权限、禁用与热生效
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
      </div>
    </div>

    <div class="commands-config-card">
      <div class="d-flex justify-space-between align-start gap-3 mb-3">
        <div>
          <div class="commands-config-title">指令配置</div>
          <div class="page-subtitle" style="margin-top: 0">
            前缀、管理员身份和禁用指令；支持下拉选择或直接输入自定义值
          </div>
        </div>
        <div class="d-flex ga-2">
          <v-btn
            size="small"
            variant="text"
            :disabled="!configDirty || savingConfig"
            @click="resetConfig"
          >
            重置
          </v-btn>
          <v-btn
            size="small"
            color="primary"
            :loading="savingConfig"
            :disabled="!configDirty"
            @click="saveConfig"
          >
            保存配置
          </v-btn>
        </div>
      </div>

      <div class="commands-config-row">
        <div class="commands-config-label">
          <div class="font-weight-medium text-body-2">启用指令系统</div>
          <div class="config-hint">关闭后所有斜杠消息都会按普通消息交给模型</div>
        </div>
        <v-switch v-model="configValues.enabled" color="primary" hide-details density="compact" />
      </div>

      <div class="commands-config-row">
        <div class="commands-config-label">
          <div class="font-weight-medium text-body-2">指令前缀</div>
          <div class="config-hint">消息以这些前缀开头时按指令处理，可输入自定义前缀</div>
        </div>
        <v-combobox
          v-model="configValues.prefixes"
          :items="prefixChoices"
          multiple
          chips
          closable-chips
          variant="outlined"
          density="compact"
          hide-details
          placeholder="选择或输入前缀"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
        />
      </div>

      <div class="commands-config-row">
        <div class="commands-config-label">
          <div class="font-weight-medium text-body-2">管理员用户（ID / UMO / 别名）</div>
          <div class="config-hint">
            支持发送者 userid、用户 friend UMO 或别名；留空时单聊默认管理员，群聊默认普通用户
          </div>
        </div>
        <v-combobox
          v-model="configValues.admin_user_ids"
          :items="adminUserOptions"
          item-title="title"
          item-value="value"
          :return-object="false"
          multiple
          chips
          closable-chips
          variant="outlined"
          density="compact"
          hide-details
          placeholder="选择用户或直接输入 ID / UMO / 别名"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
        >
          <template #item="{ props, item }">
            <v-list-item
              v-bind="props"
              :title="item.raw.title"
              :subtitle="item.raw.subtitle"
            />
          </template>
          <template #no-data>
            <v-list-item title="使用输入的自定义身份" subtitle="例如 userid、friend UMO 或别名" />
          </template>
        </v-combobox>
      </div>

      <div class="commands-config-row">
        <div class="commands-config-label">
          <div class="font-weight-medium text-body-2">禁用的指令</div>
          <div class="config-hint">被禁用的指令不会执行；也可以在下方指令卡片上直接切换</div>
        </div>
        <v-combobox
          v-model="configValues.disabled"
          :items="commandOptions"
          item-title="title"
          item-value="value"
          :return-object="false"
          multiple
          chips
          closable-chips
          variant="outlined"
          density="compact"
          hide-details
          placeholder="选择要禁用的指令，或输入指令名"
          :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
        >
          <template #item="{ props, item }">
            <v-list-item
              v-bind="props"
              :title="`/${item.raw.value}`"
              :subtitle="item.raw.subtitle"
            />
          </template>
          <template #no-data>
            <v-list-item title="使用输入的自定义指令名" subtitle="例如 help" />
          </template>
        </v-combobox>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <div class="commands-summary">
      <span class="text-caption muted">
        共 {{ commands.length }} 条指令 · 已启用 {{ enabledCount }} 条 · 管理员指令
        {{ adminCount }} 条
      </span>
    </div>

    <div v-if="!commands.length" class="commands-empty">
      <v-icon size="36" color="medium-emphasis">mdi-console-line</v-icon>
      <div class="text-caption muted mt-2">暂无已注册指令</div>
    </div>
    <div v-else class="commands-grid">
      <div v-for="cmd in commands" :key="cmd.name" class="command-card" :class="{ 'is-disabled': !cmd.enabled }">
        <div class="command-card-head">
          <div style="min-width: 0">
            <div class="d-flex align-center ga-2 flex-wrap">
              <span class="command-name mono">/{{ cmd.name }}</span>
              <v-chip
                v-if="cmd.permission === 'admin'"
                size="x-small"
                color="warning"
                variant="tonal"
              >
                管理员
              </v-chip>
              <v-chip v-if="cmd.category !== 'admin'" size="x-small" variant="tonal">
                {{ categoryLabel(cmd.category) }}
              </v-chip>
            </div>
            <div v-if="cmd.aliases?.length" class="command-aliases">
              别名：{{ cmd.aliases.map((a: string) => '/' + a).join('  ') }}
            </div>
          </div>
          <v-switch
            :model-value="cmd.enabled"
            color="primary"
            hide-details
            density="compact"
            :loading="toggling === cmd.name"
            @update:model-value="(value) => toggleCommand(cmd, Boolean(value))"
          />
        </div>
        <div class="command-desc">{{ cmd.description }}</div>
        <div class="command-usage mono">{{ cmd.usage }}</div>
      </div>
    </div>

    <div class="templates-section">
      <div class="d-flex justify-space-between align-center mb-2 flex-wrap gap-2">
        <div>
          <div class="commands-config-title">自定义指令</div>
          <div class="page-subtitle" style="margin-top: 0">
            管理员可以创建静态回复指令，支持别名、权限、作用域与 {args} / {arg1} 占位符；保存后立即生效
          </div>
        </div>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreateCustomCommand">
          新建自定义指令
        </v-btn>
      </div>
      <div v-if="!customCommands.length" class="commands-empty">
        <v-icon size="32" color="medium-emphasis">mdi-console-line</v-icon>
        <div class="text-caption muted mt-2">还没有自定义指令</div>
      </div>
      <div v-else class="commands-grid">
        <div
          v-for="item in customCommands"
          :key="item.name"
          class="command-card"
          :class="{ 'is-disabled': item.enabled === false }"
        >
          <div class="command-card-head">
            <div style="min-width: 0">
              <div class="d-flex align-center ga-2 flex-wrap">
                <span class="command-name mono">/{{ item.name }}</span>
                <v-chip v-if="item.permission === 'admin'" size="x-small" color="warning" variant="tonal">
                  管理员
                </v-chip>
                <v-chip v-if="item.enabled === false" size="x-small" variant="tonal">
                  已禁用
                </v-chip>
                <v-chip size="x-small" variant="tonal">{{ scopeLabel(item.scope) }}</v-chip>
              </div>
              <div v-if="item.aliases?.length" class="command-aliases">
                别名：{{ (item.aliases || []).map((a: string) => '/' + a).join('  ') }}
              </div>
            </div>
            <div class="d-flex ga-1">
              <v-btn
                size="x-small"
                variant="text"
                :icon="item.enabled === false ? 'mdi-toggle-switch-off-outline' : 'mdi-toggle-switch'"
                :title="item.enabled === false ? '启用' : '禁用'"
                @click="toggleCustomCommand(item)"
              />
              <v-btn
                size="x-small"
                variant="text"
                icon="mdi-pencil-outline"
                title="编辑"
                @click="openEditCustomCommand(item)"
              />
              <v-btn
                size="x-small"
                variant="text"
                color="error"
                icon="mdi-delete-outline"
                title="删除"
                @click="askDeleteCustomCommand(item)"
              />
            </div>
          </div>
          <div class="command-desc">{{ item.description || '（无描述）' }}</div>
          <div class="command-usage mono">{{ item.usage || `/${item.name}` }}</div>
          <pre class="template-preview">{{ item.response }}</pre>
        </div>
      </div>
    </div>

    <div class="templates-section">
      <div class="d-flex justify-space-between align-center mb-2 flex-wrap gap-2">
        <div>
          <div class="commands-config-title">Prompt 模板</div>
          <div class="page-subtitle" style="margin-top: 0">
            Markdown 模板会以 `/模板名` 触发，支持 $1、$@、${1:-默认值} 等参数，展开后交给模型
          </div>
        </div>
        <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreateTemplate">
          新建模板
        </v-btn>
      </div>
      <div v-if="!templates.length" class="commands-empty">
        <v-icon size="32" color="medium-emphasis">mdi-text-box-outline</v-icon>
        <div class="text-caption muted mt-2">还没有 Prompt 模板</div>
      </div>
      <div v-else class="commands-grid">
        <div v-for="tpl in templates" :key="tpl.name" class="command-card">
          <div class="command-card-head">
            <div style="min-width: 0">
              <span class="command-name mono">/{{ tpl.name }}</span>
              <span v-if="tpl.argument_hint" class="template-hint mono">
                {{ tpl.argument_hint }}
              </span>
            </div>
            <div class="d-flex ga-1">
              <v-btn
                size="x-small"
                variant="text"
                icon="mdi-pencil-outline"
                title="编辑模板"
                @click="openEditTemplate(tpl)"
              />
              <v-btn
                size="x-small"
                variant="text"
                color="error"
                icon="mdi-delete-outline"
                title="删除模板"
                @click="openDeleteTemplate(tpl)"
              />
            </div>
          </div>
          <div class="command-desc">{{ tpl.description || '（无描述）' }}</div>
          <pre class="template-preview">{{ tpl.content }}</pre>
        </div>
      </div>
    </div>

    <v-dialog v-model="customCommandDialog" max-width="680">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">
              {{ editingCommandName ? '编辑自定义指令' : '新建自定义指令' }}
            </div>
            <div class="field-hint">回复支持 {args}、{arg1}、$ARGUMENTS 占位符</div>
          </div>
          <v-btn icon variant="text" size="small" @click="customCommandDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="customCommandError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ customCommandError }}
        </v-alert>
        <v-row dense>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="customCommandForm.name"
              label="指令名（不含前缀）"
              placeholder="my-command"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
              :disabled="Boolean(editingCommandName)"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="customCommandForm.aliases"
              :items="[]"
              label="别名（可多项）"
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
            <v-text-field
              v-model="customCommandForm.description"
              label="描述"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="customCommandForm.usage"
              label="用法提示"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              v-model="customCommandForm.permission"
              :items="permissionOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="权限"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              v-model="customCommandForm.scope"
              :items="scopeOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="作用域"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12">
            <v-textarea
              v-model="customCommandForm.response"
              label="回复内容"
              placeholder="例如：已收到：{args}"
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
          <v-switch v-model="customCommandForm.enabled" label="启用该指令" hide-details />
          <div class="d-flex ga-2">
            <v-btn variant="text" @click="customCommandDialog = false">取消</v-btn>
            <v-btn color="primary" :loading="savingCustomCommand" @click="saveCustomCommand">
              保存自定义指令
            </v-btn>
          </div>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog :model-value="Boolean(customCommandDeleteTarget)" max-width="440">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">删除自定义指令</div>
        <div class="text-body-2 muted mb-4">
          确认删除「/{{ customCommandDeleteTarget?.name }}」？
        </div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="customCommandDeleteTarget = null">取消</v-btn>
          <v-btn color="error" :loading="savingCustomCommand" @click="confirmDeleteCustomCommand">
            确认删除
          </v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="templateDialog" max-width="700">
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div>
            <div class="text-h6 font-weight-semibold">
              {{ editingTemplateName ? '编辑 Prompt 模板' : '新建 Prompt 模板' }}
            </div>
            <div class="field-hint">保存后立即可在 IM 中通过 /模板名 使用</div>
          </div>
          <v-btn icon variant="text" size="small" @click="templateDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="templateError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ templateError }}
        </v-alert>
        <v-text-field
          v-model="templateForm.name"
          label="模板名称"
          variant="outlined"
          density="comfortable"
          class="mb-3"
          :disabled="Boolean(editingTemplateName)"
          placeholder="输入模板名称"
        />
        <v-text-field
          v-model="templateForm.description"
          label="描述"
          variant="outlined"
          density="comfortable"
          class="mb-3"
          placeholder="显示在 /help 和指令列表里"
        />
        <v-text-field
          v-model="templateForm.argument_hint"
          label="参数提示"
          variant="outlined"
          density="comfortable"
          class="mb-3"
          placeholder="例如 <topic> 或 [topic]"
        />
        <v-textarea
          v-model="templateForm.content"
          label="模板内容（Markdown + 参数占位符）"
          rows="8"
          variant="outlined"
          density="comfortable"
          hint="支持 $1、$2、$@ / $ARGUMENTS、${1:-默认值}、${@:1:2} 等参数替换"
          persistent-hint
        />
        <div class="d-flex justify-end ga-2 mt-4">
          <v-btn variant="text" @click="templateDialog = false">取消</v-btn>
          <v-btn color="primary" :loading="savingTemplate" @click="saveTemplate">保存模板</v-btn>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="templateDeleteDialog" max-width="460">
      <v-card class="pa-6">
        <div class="text-h6 font-weight-semibold mb-2">确认删除 Prompt 模板</div>
        <div class="page-subtitle" style="margin-top: 0">
          删除后 `/{{ deletingTemplate?.name }}` 将不再可用，确认删除吗？
        </div>
        <div class="d-flex justify-end ga-2 mt-5">
          <v-btn variant="text" @click="templateDeleteDialog = false">取消</v-btn>
          <v-btn color="error" :loading="deletingTemplateLoading" @click="confirmDeleteTemplate">
            确认删除
          </v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiDelete, apiGet, apiPut } from '@/api/client'
import { useUiStore } from '@/stores/ui'

interface CommandInfo {
  name: string
  aliases: string[]
  description: string
  usage: string
  category: string
  permission: string
  scopes: string[]
  hidden: boolean
  source: string
  enabled: boolean
}

const ui = useUiStore()
const commands = ref<CommandInfo[]>([])
const disabled = ref<string[]>([])
const loading = ref(false)
const error = ref('')
const toggling = ref('')
const savingConfig = ref(false)
const adminUserOptions = ref<Array<{ value: string; title: string; subtitle?: string }>>([])
interface CustomCommand {
  name: string
  aliases?: string[]
  description?: string
  usage?: string
  response?: string
  permission?: string
  scope?: string
  enabled?: boolean
}
const configValues = reactive({
  enabled: true,
  prefixes: ['/', '！'] as string[],
  admin_user_ids: [] as string[],
  disabled: [] as string[],
  custom_commands: [] as CustomCommand[],
})
const customCommands = computed(() => configValues.custom_commands || [])
const customCommandDialog = ref(false)
const editingCommandName = ref('')
const savingCustomCommand = ref(false)
const customCommandError = ref('')
const customCommandDeleteTarget = ref<CustomCommand | null>(null)
const customCommandForm = reactive({
  name: '',
  aliases: [] as string[],
  description: '',
  usage: '',
  response: '',
  permission: 'user',
  scope: 'all',
  enabled: true,
})
const permissionOptions = [
  { title: '所有用户', value: 'user' },
  { title: '仅管理员', value: 'admin' },
]
const scopeOptions = [
  { title: '单聊和群聊', value: 'all' },
  { title: '仅单聊', value: 'private' },
  { title: '仅群聊', value: 'group' },
]
const configOriginal = ref('')
const prefixChoices = ['/', '！', '!', '#', '?', '。']
interface PromptTemplate {
  name: string
  description: string
  argument_hint: string
  content: string
  updated_at: number
}
const templates = ref<PromptTemplate[]>([])
const templateDialog = ref(false)
const editingTemplateName = ref('')
const savingTemplate = ref(false)
const templateError = ref('')
const templateDeleteDialog = ref(false)
const deletingTemplate = ref<PromptTemplate | null>(null)
const deletingTemplateLoading = ref(false)
const templateForm = reactive({
  name: '',
  description: '',
  argument_hint: '',
  content: '',
})

const enabledCount = computed(() => commands.value.filter((c) => c.enabled).length)
const adminCount = computed(() => commands.value.filter((c) => c.permission === 'admin').length)
const configDirty = computed(
  () => JSON.stringify(configValues) !== configOriginal.value,
)
const commandOptions = computed(() =>
  commands.value.map((cmd) => ({
    value: cmd.name,
    title: cmd.name,
    subtitle: cmd.description,
  })),
)

function categoryLabel(category: string) {
  return (
    {
      general: '通用',
      session: '会话',
      memory: '记忆',
      tools: '工具与系统',
      admin: '管理员',
    }[category] || category
  )
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [res, cfg, options] = await Promise.all([
      apiGet<{ commands: CommandInfo[]; disabled: string[] }>('/commands'),
      apiGet<{ values: Record<string, any> }>('/config/commands'),
      apiGet<{ admin_users: Array<{ value: string; title: string; subtitle?: string }> }>(
        '/commands/options',
      ),
    ])
    commands.value = res.commands || []
    disabled.value = res.disabled || []
    adminUserOptions.value = options.admin_users || []
    templates.value = await apiGet<PromptTemplate[]>('/prompt-templates')
    const values = cfg.values || {}
    configValues.enabled = Boolean(values.enabled ?? true)
    configValues.prefixes = [...(values.prefixes || ['/', '！'])]
    configValues.admin_user_ids = [...(values.admin_user_ids || [])]
    configValues.disabled = [...(values.disabled || [])]
    configValues.custom_commands = Array.isArray(values.custom_commands)
      ? values.custom_commands.map((item: any) => ({ ...item }))
      : []
    configOriginal.value = JSON.stringify(configValues)
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function resetConfig() {
  const original = JSON.parse(configOriginal.value || '{}')
  Object.assign(configValues, {
    enabled: Boolean(original.enabled ?? true),
    prefixes: [...(original.prefixes || ['/', '！'])],
    admin_user_ids: [...(original.admin_user_ids || [])],
    disabled: [...(original.disabled || [])],
    custom_commands: Array.isArray(original.custom_commands)
      ? original.custom_commands.map((item: any) => ({ ...item }))
      : [],
  })
}

async function saveConfig() {
  savingConfig.value = true
  try {
    const payload = {
      enabled: configValues.enabled,
      prefixes: configValues.prefixes.map((item) => String(item).trim()).filter(Boolean),
      admin_user_ids: configValues.admin_user_ids
        .map((item) => String(item).trim())
        .filter(Boolean),
      disabled: configValues.disabled.map((item) => String(item).trim()).filter(Boolean),
      custom_commands: configValues.custom_commands,
    }
    await apiPut('/config/commands', payload)
    ui.notify('指令配置已保存')
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    savingConfig.value = false
  }
}

function scopeLabel(scope?: string) {
  return { all: '单聊+群聊', private: '仅单聊', group: '仅群聊' }[scope || 'all'] || scope || '全部'
}

function openCreateCustomCommand() {
  editingCommandName.value = ''
  customCommandError.value = ''
  Object.assign(customCommandForm, {
    name: '',
    aliases: [],
    description: '',
    usage: '',
    response: '',
    permission: 'user',
    scope: 'all',
    enabled: true,
  })
  customCommandDialog.value = true
}

function openEditCustomCommand(item: CustomCommand) {
  editingCommandName.value = item.name
  customCommandError.value = ''
  Object.assign(customCommandForm, {
    name: item.name,
    aliases: [...(item.aliases || [])],
    description: item.description || '',
    usage: item.usage || '',
    response: item.response || '',
    permission: item.permission || 'user',
    scope: item.scope || 'all',
    enabled: item.enabled !== false,
  })
  customCommandDialog.value = true
}

async function persistCustomCommands(next: CustomCommand[], message = '') {
  savingCustomCommand.value = true
  customCommandError.value = ''
  try {
    const payload = {
      enabled: configValues.enabled,
      prefixes: configValues.prefixes.map((item) => String(item).trim()).filter(Boolean),
      admin_user_ids: configValues.admin_user_ids
        .map((item) => String(item).trim())
        .filter(Boolean),
      disabled: configValues.disabled.map((item) => String(item).trim()).filter(Boolean),
      custom_commands: next,
    }
    await apiPut('/config/commands', payload)
    configValues.custom_commands = next.map((item) => ({ ...item }))
    configOriginal.value = JSON.stringify(configValues)
    if (message) ui.notify(message)
    return true
  } catch (err) {
    customCommandError.value = err instanceof Error ? err.message : String(err)
    return false
  } finally {
    savingCustomCommand.value = false
  }
}

async function saveCustomCommand() {
  const name = customCommandForm.name.trim().replace(/^[/!！]+/, '')
  if (!name) {
    customCommandError.value = '请填写指令名'
    return
  }
  if (!/^[\w\-\u4e00-\u9fff]+$/.test(name)) {
    customCommandError.value = '指令名只能包含字母、数字、下划线、短横线和中文'
    return
  }
  if (!customCommandForm.response.trim()) {
    customCommandError.value = '请填写回复内容'
    return
  }
  const payload: CustomCommand = {
    name,
    aliases: customCommandForm.aliases.map((a) => String(a).trim()).filter(Boolean),
    description: customCommandForm.description.trim(),
    usage: customCommandForm.usage.trim() || `/${name}`,
    response: customCommandForm.response,
    permission: customCommandForm.permission,
    scope: customCommandForm.scope,
    enabled: customCommandForm.enabled,
  }
  const next = [...customCommands.value]
  const exists = next.find(
    (item) => item.name.toLowerCase() === (editingCommandName.value || name).toLowerCase(),
  )
  const duplicate = next.find(
    (item) =>
      item.name.toLowerCase() === name.toLowerCase() &&
      item.name !== editingCommandName.value,
  )
  if (duplicate) {
    customCommandError.value = `指令已存在：${name}`
    return
  }
  if (exists) {
    const idx = next.indexOf(exists)
    next[idx] = payload
  } else {
    next.push(payload)
  }
  if (await persistCustomCommands(next, editingCommandName.value ? '自定义指令已保存' : '自定义指令已创建')) {
    customCommandDialog.value = false
  }
}

async function toggleCustomCommand(item: CustomCommand) {
  const next = customCommands.value.map((row) =>
    row.name === item.name ? { ...row, enabled: row.enabled === false } : row,
  )
  await persistCustomCommands(next, item.enabled === false ? '自定义指令已启用' : '自定义指令已禁用')
}

function askDeleteCustomCommand(item: CustomCommand) {
  customCommandDeleteTarget.value = item
}

async function confirmDeleteCustomCommand() {
  if (!customCommandDeleteTarget.value) return
  const targetName = customCommandDeleteTarget.value.name
  const next = customCommands.value.filter((item) => item.name !== targetName)
  if (await persistCustomCommands(next, '自定义指令已删除')) {
    customCommandDeleteTarget.value = null
  }
}

function openCreateTemplate() {
  editingTemplateName.value = ''
  templateError.value = ''
  Object.assign(templateForm, { name: '', description: '', argument_hint: '', content: '' })
  templateDialog.value = true
}

function openEditTemplate(tpl: PromptTemplate) {
  editingTemplateName.value = tpl.name
  templateError.value = ''
  Object.assign(templateForm, {
    name: tpl.name,
    description: tpl.description || '',
    argument_hint: tpl.argument_hint || '',
    content: tpl.content || '',
  })
  templateDialog.value = true
}

async function saveTemplate() {
  templateError.value = ''
  const name = templateForm.name.trim()
  if (!name) {
    templateError.value = '请填写模板名称'
    return
  }
  if (!templateForm.content.trim()) {
    templateError.value = '请填写模板内容'
    return
  }
  savingTemplate.value = true
  try {
    await apiPut(`/prompt-templates/${encodeURIComponent(name)}`, {
      description: templateForm.description,
      argument_hint: templateForm.argument_hint,
      content: templateForm.content,
    })
    templateDialog.value = false
    ui.notify('Prompt 模板已保存')
    await load()
  } catch (err) {
    templateError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingTemplate.value = false
  }
}

function openDeleteTemplate(tpl: PromptTemplate) {
  deletingTemplate.value = tpl
  templateDeleteDialog.value = true
}

async function confirmDeleteTemplate() {
  if (!deletingTemplate.value) return
  deletingTemplateLoading.value = true
  try {
    await apiDelete(`/prompt-templates/${encodeURIComponent(deletingTemplate.value.name)}`)
    templateDeleteDialog.value = false
    ui.notify('Prompt 模板已删除')
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    deletingTemplateLoading.value = false
  }
}

async function toggleCommand(cmd: CommandInfo, enabled: boolean) {
  toggling.value = cmd.name
  try {
    const current = new Set(disabled.value.map((item) => item.toLowerCase()))
    if (enabled) current.delete(cmd.name.toLowerCase())
    else current.add(cmd.name.toLowerCase())
    const nextDisabled = Array.from(current)
    await apiPut('/config/commands', { disabled: nextDisabled })
    configValues.disabled = [...nextDisabled]
    ui.notify(enabled ? `已启用 /${cmd.name}` : `已禁用 /${cmd.name}`)
    await load()
  } catch (err) {
    ui.notify(err instanceof Error ? err.message : String(err), 'error')
  } finally {
    toggling.value = ''
  }
}

onMounted(load)
</script>

<style scoped>
.commands-config-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 18px 20px;
  margin-bottom: 14px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.commands-config-title {
  font-size: 0.98rem;
  font-weight: 600;
}
.commands-config-row {
  display: grid;
  grid-template-columns: minmax(220px, 300px) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.commands-config-label {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.config-hint {
  color: var(--alice-subtle);
  font-size: 11px;
  line-height: 1.45;
}
.commands-config-row :deep(.v-field) {
  font-size: 12px;
}
.commands-config-row :deep(.v-combobox) {
  max-width: 520px;
}
@media (max-width: 900px) {
  .commands-config-row {
    grid-template-columns: 1fr;
    gap: 6px;
  }
}
.templates-section {
  margin-top: 20px;
}
.template-hint {
  margin-left: 8px;
  color: var(--alice-subtle);
  font-size: 11px;
}
.template-preview {
  margin: 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: var(--alice-subtle);
  font-family: var(--alice-font-mono);
  font-size: 10.5px;
  line-height: 1.5;
  max-height: 120px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
.commands-summary {
  margin-bottom: 10px;
}
.commands-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 60px 20px;
  border: 1px dashed var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
}
.commands-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 12px;
}
.command-card {
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition: opacity 0.15s ease;
}
.command-card.is-disabled {
  opacity: 0.58;
}
.command-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}
.command-name {
  font-size: 14px;
  font-weight: 700;
  color: rgb(var(--v-theme-primary));
}
.command-aliases {
  margin-top: 4px;
  color: var(--alice-subtle);
  font-size: 10.5px;
}
.command-desc {
  font-size: 12.5px;
  line-height: 1.55;
  color: rgba(var(--v-theme-on-surface), 0.84);
}
.command-usage {
  padding: 5px 8px;
  border-radius: 8px;
  background: rgba(var(--v-theme-on-surface), 0.04);
  color: var(--alice-subtle);
  font-size: 11px;
  word-break: break-word;
}
</style>
