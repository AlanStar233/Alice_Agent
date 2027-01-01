<template>
  <div>
    <div class="page-header">
      <div>
        <h2 class="page-title">人格与用户策略</h2>
        <div class="page-subtitle">
          定义多套人格配置，并按机器人实例、群聊、UMO 或发送者路由到对应人格
        </div>
      </div>
      <div class="d-flex ga-2">
        <v-btn variant="tonal" prepend-icon="mdi-refresh" :loading="loading" @click="load">
          刷新
        </v-btn>
        <v-btn
          color="primary"
          prepend-icon="mdi-plus"
          :disabled="!profiles.length"
          @click="openCreateRule"
        >
          新建路由规则
        </v-btn>
        <v-btn color="primary" variant="tonal" prepend-icon="mdi-plus" @click="openCreateProfile">
          新建人格配置
        </v-btn>
      </div>
    </div>

    <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
      {{ error }}
    </v-alert>

    <v-card class="section-card profiles-settings-card mb-4">
      <div class="config-form">
        <div class="config-row">
          <div class="property-info">
            <div class="property-name">启用人格与用户路由</div>
            <div class="property-hint">
              关闭后所有消息使用机器人实例或全局 Agent 配置，不匹配人格配置
            </div>
          </div>
          <div class="config-input config-input--switch">
            <v-switch
              :model-value="configEnabled"
              :loading="savingSettings"
              hide-details
              @update:model-value="setRoutingEnabled"
            />
          </div>
        </div>
        <div class="config-row">
          <div class="property-info">
            <div class="property-name">默认人格配置</div>
            <div class="property-hint">
              没有命中任何路由规则时使用；留空则使用机器人实例或全局 Agent 配置
            </div>
          </div>
          <div class="config-input profile-default-select">
            <v-select
              :model-value="defaultProfileId"
              :items="profileSelectItems"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              placeholder="使用全局/机器人默认配置"
              :loading="loading"
              clearable
              hide-details
              @update:model-value="setDefaultProfile"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-select>
          </div>
        </div>
      </div>
    </v-card>

    <div class="profiles-section">
      <div class="section-head-row">
        <div>
          <div class="dashboard-section-title">人格配置</div>
          <div class="section-subtitle">可被多条路由规则复用；机器人实例单独保存的 Agent 配置优先级更高</div>
        </div>
        <span class="text-caption muted">{{ profiles.length }} 个配置</span>
      </div>
      <v-card class="section-card">
        <v-table density="comfortable">
          <thead>
            <tr>
              <th>人格配置</th>
              <th>覆盖内容</th>
              <th style="width: 110px">状态</th>
              <th style="width: 250px" />
            </tr>
          </thead>
          <tbody>
            <tr v-for="profile in profiles" :key="profile.id">
              <td>
                <div class="d-flex align-center ga-2 flex-wrap">
                  <span class="font-weight-medium">{{ profile.name || profile.id }}</span>
                  <v-chip size="x-small" variant="tonal" color="primary" class="mono">
                    {{ profile.id }}
                  </v-chip>
                </div>
                <div v-if="profile.description" class="text-caption muted mt-1">
                  {{ profile.description }}
                </div>
              </td>
              <td>
                <div class="d-flex flex-wrap ga-1">
                  <v-chip
                    size="x-small"
                    variant="tonal"
                    :color="profile.model_id ? 'primary' : 'default'"
                    :title="profile.model_id || '继承当前模型'"
                  >
                    {{ profile.model_id || '继承模型' }}
                  </v-chip>
                  <v-chip
                    size="x-small"
                    variant="tonal"
                    :color="profile.system_prompt ? 'primary' : 'default'"
                  >
                    {{ profile.system_prompt ? '自定义 Prompt' : '继承 Prompt' }}
                  </v-chip>
                  <v-chip
                    v-if="profile.agent_name"
                    size="x-small"
                    variant="tonal"
                    color="primary"
                  >
                    名称：{{ profile.agent_name }}
                  </v-chip>
                  <v-chip
                    v-if="overrideCount(profile)"
                    size="x-small"
                    variant="tonal"
                    :title="overrideSummary(profile)"
                  >
                    +{{ overrideCount(profile) }} 项策略覆盖
                  </v-chip>
                </div>
              </td>
              <td>
                <v-chip
                  size="small"
                  :color="profile.enabled !== false ? 'success' : 'default'"
                  variant="tonal"
                >
                  {{ profile.enabled !== false ? '已启用' : '已禁用' }}
                </v-chip>
              </td>
              <td class="text-right">
                <div class="table-actions">
                  <v-btn
                    size="small"
                    :color="profile.enabled !== false ? 'warning' : 'success'"
                    variant="tonal"
                    :disabled="saving"
                    @click="toggleProfile(profile)"
                  >
                    {{ profile.enabled !== false ? '禁用' : '启用' }}
                  </v-btn>
                  <v-btn
                    size="small"
                    color="primary"
                    variant="tonal"
                    prepend-icon="mdi-pencil-outline"
                    @click="openEditProfile(profile)"
                  >
                    编辑
                  </v-btn>
                  <v-btn
                    size="small"
                    color="error"
                    variant="tonal"
                    prepend-icon="mdi-delete-outline"
                    @click="askDeleteProfile(profile)"
                  >
                    删除
                  </v-btn>
                </div>
              </td>
            </tr>
            <tr v-if="!profiles.length && !loading">
              <td colspan="4" class="text-center muted py-10">
                还没有人格配置，点击右上角「新建人格配置」创建第一套人格
              </td>
            </tr>
          </tbody>
        </v-table>
      </v-card>
    </div>

    <div class="profiles-section">
      <div class="section-head-row">
        <div>
          <div class="dashboard-section-title">用户与群聊路由规则</div>
          <div class="section-subtitle">
            按优先级从高到低匹配；多个条件同时填写时需全部满足；命中结果可在 Trace 查看
          </div>
        </div>
        <span class="text-caption muted">{{ rules.length }} 条规则</span>
      </div>
      <v-card class="section-card">
        <v-table density="comfortable">
          <thead>
            <tr>
              <th style="width: 130px">优先级</th>
              <th>匹配条件</th>
              <th style="width: 220px">目标人格配置</th>
              <th style="width: 100px">状态</th>
              <th style="width: 250px" />
            </tr>
          </thead>
          <tbody>
            <tr v-for="(rule, idx) in rules" :key="rule.id || idx">
              <td>
                <div class="mono font-weight-medium">{{ rule.priority ?? 0 }}</div>
                <div v-if="rule.id" class="text-caption muted mono">{{ rule.id }}</div>
              </td>
              <td>
                <div class="d-flex flex-wrap ga-1">
                  <v-chip
                    v-for="condition in ruleConditions(rule)"
                    :key="condition.full || condition.label"
                    size="x-small"
                    variant="tonal"
                    :title="condition.full || condition.label"
                  >
                    {{ condition.label }}
                  </v-chip>
                </div>
              </td>
              <td>
                <template v-if="profileForRule(rule)">
                  <div class="d-flex align-center ga-2">
                    <v-chip
                      size="small"
                      :color="profileForRule(rule)?.enabled !== false ? 'primary' : 'default'"
                      variant="tonal"
                    >
                      {{ profileForRule(rule)?.name || profileForRule(rule)?.id }}
                    </v-chip>
                    <span class="text-caption muted mono">{{ rule.profile_id }}</span>
                  </div>
                </template>
                <v-chip v-else size="small" color="error" variant="tonal">
                  配置不存在：{{ rule.profile_id }}
                </v-chip>
              </td>
              <td>
                <v-chip
                  size="small"
                  :color="rule.enabled !== false ? 'success' : 'default'"
                  variant="tonal"
                >
                  {{ rule.enabled !== false ? '已启用' : '已禁用' }}
                </v-chip>
              </td>
              <td class="text-right">
                <div class="table-actions">
                  <v-btn
                    size="small"
                    :color="rule.enabled !== false ? 'warning' : 'success'"
                    variant="tonal"
                    :disabled="saving"
                    @click="toggleRule(rule, idx)"
                  >
                    {{ rule.enabled !== false ? '禁用' : '启用' }}
                  </v-btn>
                  <v-btn
                    size="small"
                    color="primary"
                    variant="tonal"
                    prepend-icon="mdi-pencil-outline"
                    @click="openEditRule(rule, idx)"
                  >
                    编辑
                  </v-btn>
                  <v-btn
                    size="small"
                    color="error"
                    variant="tonal"
                    prepend-icon="mdi-delete-outline"
                    @click="askDeleteRule(rule, idx)"
                  >
                    删除
                  </v-btn>
                </div>
              </td>
            </tr>
            <tr v-if="!rules.length && !loading">
              <td colspan="5" class="text-center muted py-10">
                {{ profiles.length ? '还没有路由规则，点击右上角「新建路由规则」' : '请先创建人格配置，再添加路由规则' }}
              </td>
            </tr>
          </tbody>
        </v-table>
      </v-card>
    </div>

    <!-- Profile editor -->
    <v-dialog v-model="profileDialog" max-width="780" scrollable>
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div class="text-h6 font-weight-semibold">
            {{ editingProfileId ? '编辑人格配置' : '新建人格配置' }}
          </div>
          <v-btn icon variant="text" size="small" @click="profileDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="profileError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ profileError }}
        </v-alert>
        <v-row dense>
          <v-col cols="12" md="5">
            <v-text-field
              v-model="profileForm.id"
              label="配置 ID"
              placeholder="profile-1"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
              :disabled="Boolean(editingProfileId)"
            />
          </v-col>
          <v-col cols="12" md="7">
            <v-text-field
              v-model="profileForm.name"
              label="显示名称"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12">
            <v-text-field
              v-model="profileForm.description"
              label="描述（可选）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="profileForm.agent_name"
              label="Agent 名称覆盖（留空继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="profileForm.model_id"
              :items="modelOptions"
              item-title="title"
              item-value="value"
              :return-object="false"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="聊天模型覆盖（留空继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              class="mb-3"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-combobox>
          </v-col>
          <v-col cols="12">
            <v-textarea
              v-model="profileForm.system_prompt"
              label="System Prompt 覆盖（留空继承；填写后完全覆盖当前 System Prompt）"
              variant="outlined"
              density="comfortable"
              hide-details
              rows="4"
              auto-grow
              class="mb-3"
            />
          </v-col>
        </v-row>

        <div class="text-subtitle-2 font-weight-semibold mb-2 mt-1">策略覆盖</div>
        <div class="text-caption muted mb-3">以下字段可使用默认继承；数值 0 或 -1 表示继承</div>
        <v-row dense>
          <v-col cols="12" md="6">
            <v-select
              v-model="profileForm.reasoning_visible"
              :items="showOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="思考过程显示"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              v-model="profileForm.show_tool_progress"
              :items="showOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="工具调用进度显示"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model.number="profileForm.max_steps"
              type="number"
              min="0"
              max="64"
              label="最大工具步数（0 继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model.number="profileForm.tool_call_timeout"
              type="number"
              min="0"
              max="600"
              label="工具调用超时秒数（0 继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model.number="profileForm.tool_result_max_chars"
              type="number"
              min="-1"
              max="500000"
              label="工具结果最大字符数（-1 继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              v-model="profileForm.thinking_level"
              :items="thinkingOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="默认思考等级"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model.number="profileForm.history_image_limit"
              type="number"
              min="-1"
              max="20"
              label="历史图片保留数量（-1 继承）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              v-model="profileForm.compaction_enabled"
              :items="compactionOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="自动上下文压缩"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
        </v-row>
        <div class="d-flex justify-space-between align-center mt-4">
          <v-switch
            v-model="profileForm.enabled"
            label="启用该人格配置"
            hide-details
          />
          <div class="d-flex ga-2">
            <v-btn variant="text" @click="profileDialog = false">取消</v-btn>
            <v-btn color="primary" :loading="saving" @click="saveProfile">保存人格配置</v-btn>
          </div>
        </div>
      </v-card>
    </v-dialog>

    <!-- Rule editor -->
    <v-dialog v-model="ruleDialog" max-width="720" scrollable>
      <v-card class="pa-6">
        <div class="d-flex justify-space-between align-center mb-4">
          <div class="text-h6 font-weight-semibold">
            {{ editingRuleIndex >= 0 ? '编辑路由规则' : '新建路由规则' }}
          </div>
          <v-btn icon variant="text" size="small" @click="ruleDialog = false">
            <v-icon>mdi-close</v-icon>
          </v-btn>
        </div>
        <v-alert v-if="ruleError" type="error" variant="tonal" density="compact" class="mb-3">
          {{ ruleError }}
        </v-alert>
        <v-row dense>
          <v-col cols="12" md="8">
            <v-select
              v-model="ruleForm.profile_id"
              :items="profileSelectItems"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="目标人格配置"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-select>
          </v-col>
          <v-col cols="12" md="4">
            <v-text-field
              v-model.number="ruleForm.priority"
              type="number"
              min="0"
              label="优先级（越大越先）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-combobox
              v-model="ruleForm.bot_id"
              :items="botOptions"
              item-title="title"
              item-value="value"
              :return-object="false"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="机器人实例（留空不限制）"
              variant="outlined"
              density="comfortable"
              hide-details
              clearable
              class="mb-3"
            >
              <template #item="{ props: itemProps, item }">
                <v-list-item
                  v-bind="itemProps"
                  :title="item.raw.title"
                  :subtitle="item.raw.subtitle"
                />
              </template>
            </v-combobox>
          </v-col>
          <v-col cols="12" md="6">
            <v-select
              v-model="ruleForm.chat_type"
              :items="chatTypeOptions"
              item-title="title"
              item-value="value"
              :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
              label="会话类型"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="ruleForm.umo"
              label="UMO 精确匹配（可选）"
              placeholder="wecom_ai_bot:bot-1:group:<chat_id>"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="ruleForm.umo_prefix"
              label="UMO 前缀匹配（可选）"
              placeholder="wecom_ai_bot:bot-1:group:"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="ruleForm.sender_id"
              label="发送者 ID（可选）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12" md="6">
            <v-text-field
              v-model="ruleForm.group_id"
              label="群 ID（可选）"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
          <v-col cols="12">
            <v-text-field
              v-model="ruleForm.id"
              label="规则 ID（可选）"
              placeholder="group-policy-1"
              variant="outlined"
              density="comfortable"
              hide-details
              class="mb-3"
            />
          </v-col>
        </v-row>
        <div class="text-caption muted mb-3">
          留空全部条件表示匹配所有消息；多个条件同时填写需全部满足。
        </div>
        <div class="d-flex justify-space-between align-center">
          <v-switch v-model="ruleForm.enabled" label="启用该路由规则" hide-details />
          <div class="d-flex ga-2">
            <v-btn variant="text" @click="ruleDialog = false">取消</v-btn>
            <v-btn color="primary" :loading="saving" @click="saveRule">保存路由规则</v-btn>
          </div>
        </div>
      </v-card>
    </v-dialog>

    <v-dialog v-model="deleteDialog.open" max-width="460">
      <v-card class="pa-6">
        <div class="text-h6 mb-2">{{ deleteDialog.title }}</div>
        <div class="text-body-2 muted mb-4">{{ deleteDialog.message }}</div>
        <div class="d-flex justify-end ga-2">
          <v-btn variant="text" @click="deleteDialog.open = false">取消</v-btn>
          <v-btn color="error" :loading="saving" @click="confirmDelete">确认删除</v-btn>
        </div>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { apiGet, apiPut } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { cloneDeep } from '@/utils/schema'

interface ProfileItem {
  id: string
  name?: string
  description?: string
  enabled?: boolean
  agent_name?: string
  model_id?: string
  system_prompt?: string
  reasoning_visible?: string
  show_tool_progress?: string
  max_steps?: number
  tool_call_timeout?: number
  tool_result_max_chars?: number
  thinking_level?: string
  history_image_limit?: number
  compaction_enabled?: string
}

interface RuleItem {
  id?: string
  profile_id: string
  enabled?: boolean
  priority?: number
  bot_id?: string
  umo?: string
  umo_prefix?: string
  chat_type?: string
  sender_id?: string
  group_id?: string
}

interface ProfilesConfig {
  enabled: boolean
  default_profile_id: string
  profiles: ProfileItem[]
  rules: RuleItem[]
}

interface SelectItem {
  title: string
  value: string
  subtitle?: string
}

const ui = useUiStore()
const loading = ref(true)
const saving = ref(false)
const savingSettings = ref(false)
const error = ref('')
const configValues = ref<ProfilesConfig>({
  enabled: true,
  default_profile_id: '',
  profiles: [],
  rules: [],
})
const modelOptions = ref<SelectItem[]>([])
const botOptions = ref<SelectItem[]>([])

const showOptions = [
  { title: '继承', value: 'inherit' },
  { title: '显示', value: 'show' },
  { title: '隐藏', value: 'hide' },
]
const thinkingOptions = [
  { title: '继承', value: 'inherit' },
  { title: 'auto', value: 'auto' },
  { title: 'low', value: 'low' },
  { title: 'medium', value: 'medium' },
  { title: 'high', value: 'high' },
]
const compactionOptions = [
  { title: '继承', value: 'inherit' },
  { title: '启用', value: 'on' },
  { title: '关闭', value: 'off' },
]
const chatTypeOptions = [
  { title: '不限', value: 'any' },
  { title: '单聊', value: 'friend' },
  { title: '群聊', value: 'group' },
]

const configEnabled = computed(() => configValues.value.enabled !== false)
const defaultProfileId = computed(() => configValues.value.default_profile_id || '')
const profiles = computed(() => configValues.value.profiles || [])
const rules = computed(() => configValues.value.rules || [])
const profileSelectItems = computed<SelectItem[]>(() =>
  profiles.value.map((profile) => ({
    title: profile.name || profile.id,
    value: profile.id,
    subtitle: [profile.id, profile.description].filter(Boolean).join(' · '),
  })),
)

const profileDialog = ref(false)
const editingProfileId = ref('')
const profileError = ref('')
const profileForm = reactive({
  id: '',
  name: '',
  description: '',
  enabled: true,
  agent_name: '',
  model_id: '',
  system_prompt: '',
  reasoning_visible: 'inherit',
  show_tool_progress: 'inherit',
  max_steps: 0,
  tool_call_timeout: 0,
  tool_result_max_chars: -1,
  thinking_level: 'inherit',
  history_image_limit: -1,
  compaction_enabled: 'inherit',
})

const ruleDialog = ref(false)
const editingRuleIndex = ref(-1)
const ruleError = ref('')
const ruleForm = reactive({
  id: '',
  profile_id: '',
  enabled: true,
  priority: 0,
  bot_id: '',
  umo: '',
  umo_prefix: '',
  chat_type: 'any',
  sender_id: '',
  group_id: '',
})

const deleteDialog = reactive({
  open: false,
  kind: '' as 'profile' | 'rule' | '',
  profileId: '',
  ruleIndex: -1,
  title: '',
  message: '',
})

function normalizeConfig(raw: Partial<ProfilesConfig> | null | undefined): ProfilesConfig {
  return {
    enabled: raw?.enabled !== false,
    default_profile_id: String(raw?.default_profile_id || ''),
    profiles: Array.isArray(raw?.profiles)
      ? raw!.profiles
          .filter((item) => item && typeof item === 'object')
          .map((item) => ({
            id: String(item.id || ''),
            name: String(item.name || ''),
            description: String(item.description || ''),
            enabled: item.enabled !== false,
            agent_name: String(item.agent_name || ''),
            model_id: String(item.model_id || ''),
            system_prompt: String(item.system_prompt || ''),
            reasoning_visible: String(item.reasoning_visible || 'inherit'),
            show_tool_progress: String(item.show_tool_progress || 'inherit'),
            max_steps: Number(item.max_steps ?? 0) || 0,
            tool_call_timeout: Number(item.tool_call_timeout ?? 0) || 0,
            tool_result_max_chars:
              item.tool_result_max_chars === undefined || item.tool_result_max_chars === null
                ? -1
                : Number(item.tool_result_max_chars),
            thinking_level: String(item.thinking_level || 'inherit'),
            history_image_limit:
              item.history_image_limit === undefined || item.history_image_limit === null
                ? -1
                : Number(item.history_image_limit),
            compaction_enabled: String(item.compaction_enabled || 'inherit'),
          }))
      : [],
    rules: Array.isArray(raw?.rules)
      ? raw!.rules
          .filter((item) => item && typeof item === 'object')
          .map((item) => ({
            id: String(item.id || ''),
            profile_id: String(item.profile_id || ''),
            enabled: item.enabled !== false,
            priority: Number(item.priority ?? 0) || 0,
            bot_id: String(item.bot_id || ''),
            umo: String(item.umo || ''),
            umo_prefix: String(item.umo_prefix || ''),
            chat_type: String(item.chat_type || 'any'),
            sender_id: String(item.sender_id || ''),
            group_id: String(item.group_id || ''),
          }))
      : [],
  }
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [profileRes, providerRes, botRes] = await Promise.all([
      apiGet<{ values: ProfilesConfig }>('/config/profiles'),
      apiGet<{
        models?: Array<{ id: string; model?: string; enable?: boolean; model_type?: string }>
      }>('/providers').catch(() => ({ models: [] })),
      apiGet<Array<{ id: string; name: string; type: string }>>('/bots').catch(() => []),
    ])
    configValues.value = normalizeConfig(profileRes.values)
    modelOptions.value = (providerRes.models || [])
      .filter((model) => model.enable !== false && (!model.model_type || model.model_type === 'chat'))
      .map((model) => ({
        title: model.id,
        value: model.id,
        subtitle: model.model || '',
      }))
    botOptions.value = (botRes || []).map((bot) => ({
      title: bot.name || bot.id,
      value: bot.id,
      subtitle: `${bot.type} · ${bot.id}`,
    }))
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function persist(next: ProfilesConfig, message = '') {
  saving.value = true
  error.value = ''
  try {
    const res = await apiPut<{ values: ProfilesConfig }>('/config/profiles', next)
    configValues.value = normalizeConfig(res.values || next)
    if (message) ui.notify(message)
    return true
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
    ui.notify(error.value, 'error')
    return false
  } finally {
    saving.value = false
  }
}

async function setRoutingEnabled(value: boolean | null) {
  const next = cloneDeep(configValues.value)
  next.enabled = Boolean(value)
  savingSettings.value = true
  try {
    await persist(next, next.enabled ? '已启用人格与用户路由' : '已关闭人格与用户路由')
  } finally {
    savingSettings.value = false
  }
}

async function setDefaultProfile(value: string | null) {
  const next = cloneDeep(configValues.value)
  next.default_profile_id = String(value || '')
  await persist(next, next.default_profile_id ? '已更新默认人格配置' : '已清除默认人格配置')
}

function openCreateProfile() {
  editingProfileId.value = ''
  Object.assign(profileForm, {
    id: '',
    name: '',
    description: '',
    enabled: true,
    agent_name: '',
    model_id: '',
    system_prompt: '',
    reasoning_visible: 'inherit',
    show_tool_progress: 'inherit',
    max_steps: 0,
    tool_call_timeout: 0,
    tool_result_max_chars: -1,
    thinking_level: 'inherit',
    history_image_limit: -1,
    compaction_enabled: 'inherit',
  })
  profileError.value = ''
  profileDialog.value = true
}

function openEditProfile(profile: ProfileItem) {
  editingProfileId.value = profile.id
  Object.assign(profileForm, {
    id: profile.id,
    name: profile.name || '',
    description: profile.description || '',
    enabled: profile.enabled !== false,
    agent_name: profile.agent_name || '',
    model_id: profile.model_id || '',
    system_prompt: profile.system_prompt || '',
    reasoning_visible: profile.reasoning_visible || 'inherit',
    show_tool_progress: profile.show_tool_progress || 'inherit',
    max_steps: Number(profile.max_steps ?? 0),
    tool_call_timeout: Number(profile.tool_call_timeout ?? 0),
    tool_result_max_chars:
      profile.tool_result_max_chars === undefined || profile.tool_result_max_chars === null
        ? -1
        : Number(profile.tool_result_max_chars),
    thinking_level: profile.thinking_level || 'inherit',
    history_image_limit:
      profile.history_image_limit === undefined || profile.history_image_limit === null
        ? -1
        : Number(profile.history_image_limit),
    compaction_enabled: profile.compaction_enabled || 'inherit',
  })
  profileError.value = ''
  profileDialog.value = true
}

function toInt(value: unknown, fallback: number) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

async function saveProfile() {
  profileError.value = ''
  const id = String(profileForm.id || '').trim()
  if (!id) {
    profileError.value = '请填写配置 ID'
    return
  }
  if (!/^[A-Za-z0-9_.-]+$/.test(id)) {
    profileError.value = '配置 ID 只能包含字母、数字、下划线、点和短横线'
    return
  }
  if (
    (!editingProfileId.value || editingProfileId.value !== id) &&
    profiles.value.some((item) => item.id === id)
  ) {
    profileError.value = `配置 ID 已存在：${id}`
    return
  }
  const payload: ProfileItem = {
    id,
    name: String(profileForm.name || '').trim(),
    description: String(profileForm.description || '').trim(),
    enabled: Boolean(profileForm.enabled),
    agent_name: String(profileForm.agent_name || '').trim(),
    model_id: String(profileForm.model_id || '').trim(),
    system_prompt: String(profileForm.system_prompt || ''),
    reasoning_visible: profileForm.reasoning_visible || 'inherit',
    show_tool_progress: profileForm.show_tool_progress || 'inherit',
    max_steps: toInt(profileForm.max_steps, 0),
    tool_call_timeout: toInt(profileForm.tool_call_timeout, 0),
    tool_result_max_chars: toInt(profileForm.tool_result_max_chars, -1),
    thinking_level: profileForm.thinking_level || 'inherit',
    history_image_limit: toInt(profileForm.history_image_limit, -1),
    compaction_enabled: profileForm.compaction_enabled || 'inherit',
  }
  const next = cloneDeep(configValues.value)
  const idx = next.profiles.findIndex((item) => item.id === editingProfileId.value)
  if (idx >= 0) {
    const oldId = next.profiles[idx].id
    next.profiles[idx] = payload
    if (oldId !== id) {
      next.rules.forEach((rule) => {
        if (rule.profile_id === oldId) rule.profile_id = id
      })
      if (next.default_profile_id === oldId) next.default_profile_id = id
    }
  } else {
    next.profiles.push(payload)
  }
  if (await persist(next, editingProfileId.value ? '人格配置已保存' : '人格配置已创建')) {
    profileDialog.value = false
  }
}

function askDeleteProfile(profile: ProfileItem) {
  const used = rules.value.filter((rule) => rule.profile_id === profile.id).length
  deleteDialog.open = true
  deleteDialog.kind = 'profile'
  deleteDialog.profileId = profile.id
  deleteDialog.ruleIndex = -1
  deleteDialog.title = '删除人格配置'
  deleteDialog.message = used
    ? `确认删除「${profile.name || profile.id}」？引用它的 ${used} 条路由规则也会一并删除。`
    : `确认删除「${profile.name || profile.id}」？`
}

function openCreateRule() {
  if (!profiles.value.length) {
    ui.notify('请先创建人格配置', 'warning')
    return
  }
  editingRuleIndex.value = -1
  Object.assign(ruleForm, {
    id: '',
    profile_id: profiles.value[0]?.id || '',
    enabled: true,
    priority: 0,
    bot_id: '',
    umo: '',
    umo_prefix: '',
    chat_type: 'any',
    sender_id: '',
    group_id: '',
  })
  ruleError.value = ''
  ruleDialog.value = true
}

function openEditRule(rule: RuleItem, index: number) {
  editingRuleIndex.value = index
  Object.assign(ruleForm, {
    id: rule.id || '',
    profile_id: rule.profile_id || '',
    enabled: rule.enabled !== false,
    priority: Number(rule.priority ?? 0),
    bot_id: rule.bot_id || '',
    umo: rule.umo || '',
    umo_prefix: rule.umo_prefix || '',
    chat_type: rule.chat_type || 'any',
    sender_id: rule.sender_id || '',
    group_id: rule.group_id || '',
  })
  ruleError.value = ''
  ruleDialog.value = true
}

async function saveRule() {
  ruleError.value = ''
  if (!ruleForm.profile_id) {
    ruleError.value = '请选择目标人格配置'
    return
  }
  const payload: RuleItem = {
    id: String(ruleForm.id || '').trim(),
    profile_id: ruleForm.profile_id,
    enabled: Boolean(ruleForm.enabled),
    priority: toInt(ruleForm.priority, 0),
    bot_id: String(ruleForm.bot_id || '').trim(),
    umo: String(ruleForm.umo || '').trim(),
    umo_prefix: String(ruleForm.umo_prefix || '').trim(),
    chat_type: ruleForm.chat_type || 'any',
    sender_id: String(ruleForm.sender_id || '').trim(),
    group_id: String(ruleForm.group_id || '').trim(),
  }
  const next = cloneDeep(configValues.value)
  if (editingRuleIndex.value >= 0) {
    next.rules[editingRuleIndex.value] = payload
  } else {
    next.rules.push(payload)
  }
  if (await persist(next, editingRuleIndex.value >= 0 ? '路由规则已保存' : '路由规则已创建')) {
    ruleDialog.value = false
  }
}

function askDeleteRule(rule: RuleItem, index: number) {
  deleteDialog.open = true
  deleteDialog.kind = 'rule'
  deleteDialog.profileId = ''
  deleteDialog.ruleIndex = index
  deleteDialog.title = '删除路由规则'
  deleteDialog.message = `确认删除路由规则「${rule.id || `#${index + 1}`}」？`
}

async function toggleProfile(profile: ProfileItem) {
  const next = cloneDeep(configValues.value)
  const target = next.profiles.find((item) => item.id === profile.id)
  if (!target) return
  target.enabled = target.enabled === false
  await persist(next, target.enabled ? '人格配置已启用' : '人格配置已禁用')
}

async function toggleRule(rule: RuleItem, index: number) {
  const next = cloneDeep(configValues.value)
  const idx =
    index >= 0 && index < next.rules.length && next.rules[index].profile_id === rule.profile_id
      ? index
      : next.rules.findIndex(
          (item) =>
            (item.id && item.id === rule.id) ||
            (item.profile_id === rule.profile_id &&
              item.priority === rule.priority &&
              item.umo === rule.umo &&
              item.bot_id === rule.bot_id),
        )
  if (idx < 0) return
  next.rules[idx].enabled = next.rules[idx].enabled === false
  await persist(next, next.rules[idx].enabled ? '路由规则已启用' : '路由规则已禁用')
}

async function confirmDelete() {
  if (deleteDialog.kind === 'profile') {
    const next = cloneDeep(configValues.value)
    next.profiles = next.profiles.filter((item) => item.id !== deleteDialog.profileId)
    next.rules = next.rules.filter((rule) => rule.profile_id !== deleteDialog.profileId)
    if (next.default_profile_id === deleteDialog.profileId) next.default_profile_id = ''
    if (await persist(next, '人格配置已删除')) deleteDialog.open = false
  } else if (deleteDialog.kind === 'rule') {
    const next = cloneDeep(configValues.value)
    if (deleteDialog.ruleIndex >= 0 && deleteDialog.ruleIndex < next.rules.length) {
      next.rules.splice(deleteDialog.ruleIndex, 1)
    }
    if (await persist(next, '路由规则已删除')) deleteDialog.open = false
  }
}

function profileForRule(rule: RuleItem) {
  return profiles.value.find((item) => item.id === rule.profile_id)
}

function overrideCount(profile: ProfileItem) {
  let count = 0
  if (profile.agent_name) count += 1
  if (profile.reasoning_visible && profile.reasoning_visible !== 'inherit') count += 1
  if (profile.show_tool_progress && profile.show_tool_progress !== 'inherit') count += 1
  if (Number(profile.max_steps || 0) > 0) count += 1
  if (Number(profile.tool_call_timeout || 0) > 0) count += 1
  if (Number(profile.tool_result_max_chars ?? -1) >= 0) count += 1
  if (profile.thinking_level && profile.thinking_level !== 'inherit') count += 1
  if (Number(profile.history_image_limit ?? -1) >= 0) count += 1
  if (profile.compaction_enabled && profile.compaction_enabled !== 'inherit') count += 1
  return count
}

function overrideSummary(profile: ProfileItem) {
  const parts: string[] = []
  if (profile.agent_name) parts.push(`Agent 名称: ${profile.agent_name}`)
  if (profile.reasoning_visible && profile.reasoning_visible !== 'inherit') {
    parts.push(`思考过程: ${profile.reasoning_visible === 'show' ? '显示' : '隐藏'}`)
  }
  if (profile.show_tool_progress && profile.show_tool_progress !== 'inherit') {
    parts.push(`工具进度: ${profile.show_tool_progress === 'show' ? '显示' : '隐藏'}`)
  }
  if (Number(profile.max_steps || 0) > 0) parts.push(`最大步数: ${profile.max_steps}`)
  if (Number(profile.tool_call_timeout || 0) > 0) {
    parts.push(`工具超时: ${profile.tool_call_timeout}s`)
  }
  if (Number(profile.tool_result_max_chars ?? -1) >= 0) {
    parts.push(`工具结果上限: ${profile.tool_result_max_chars}`)
  }
  if (profile.thinking_level && profile.thinking_level !== 'inherit') {
    parts.push(`思考等级: ${profile.thinking_level}`)
  }
  if (Number(profile.history_image_limit ?? -1) >= 0) {
    parts.push(`历史图片: ${profile.history_image_limit}`)
  }
  if (profile.compaction_enabled && profile.compaction_enabled !== 'inherit') {
    parts.push(`自动压缩: ${profile.compaction_enabled === 'on' ? '启用' : '关闭'}`)
  }
  return parts.join(' · ')
}

function shortText(value?: string, max = 28) {
  const text = String(value || '')
  return text.length > max ? `${text.slice(0, max - 1)}…` : text
}

function ruleConditions(rule: RuleItem) {
  const conditions: Array<{ label: string; full?: string }> = []
  if (rule.bot_id) {
    conditions.push({ label: `机器人 ${shortText(rule.bot_id, 20)}`, full: rule.bot_id })
  }
  if (rule.chat_type && rule.chat_type !== 'any') {
    conditions.push({ label: rule.chat_type === 'group' ? '群聊' : '单聊' })
  }
  if (rule.umo) conditions.push({ label: `UMO ${shortText(rule.umo)}`, full: rule.umo })
  if (rule.umo_prefix) {
    conditions.push({ label: `前缀 ${shortText(rule.umo_prefix)}`, full: rule.umo_prefix })
  }
  if (rule.sender_id) {
    conditions.push({ label: `发送者 ${shortText(rule.sender_id, 20)}`, full: rule.sender_id })
  }
  if (rule.group_id) {
    conditions.push({ label: `群 ${shortText(rule.group_id, 20)}`, full: rule.group_id })
  }
  if (!conditions.length) conditions.push({ label: '全部消息' })
  return conditions
}

onMounted(load)
</script>

<style scoped>
.profiles-settings-card {
  overflow: hidden;
}
.profile-default-select {
  width: 360px;
  max-width: 100%;
}
.profiles-section {
  margin-bottom: 20px;
}
.profiles-section :deep(.v-table__wrapper table) {
  min-width: 760px;
}
</style>
