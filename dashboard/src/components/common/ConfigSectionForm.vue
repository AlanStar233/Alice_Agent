<template>
  <v-card
    class="section-card config-section-card"
    :class="{ 'config-section-card--embedded': embedded }"
  >
    <div v-if="!hideHeader" class="config-section-head">
      <div>
        <h3 class="text-h6 font-weight-semibold mb-1">{{ section?.label || sectionKey }}</h3>
        <div class="page-subtitle" style="margin-top: 0">{{ section?.description }}</div>
      </div>
      <div class="d-flex align-center ga-2 flex-wrap">
        <v-chip
          v-if="botId || endpoint"
          size="small"
          :color="hasOverride ? 'primary' : 'default'"
          variant="tonal"
        >
          {{ hasOverride ? '机器人独立配置' : '继承全局' }}
        </v-chip>
        <v-chip
          v-if="section && !section.hot_reload"
          size="small"
          color="warning"
          variant="tonal"
        >
          修改后需重启
        </v-chip>
      </div>
    </div>

    <v-skeleton-loader v-if="loading" type="article" class="pa-5" />
    <template v-else>
      <div class="px-5 pt-2">
        <v-alert v-if="generalError" type="error" variant="tonal" class="mb-4" density="compact">
          {{ generalError }}
        </v-alert>
        <div v-if="section" class="config-form">
          <SchemaForm
            v-model="values"
            :fields="visibleFields"
            :errors="fieldErrors"
            :path-prefix="''"
            :field-suggestions="fieldSuggestions"
          />
        </div>
        <div v-if="restartRequired" class="mb-3">
          <v-alert type="warning" variant="tonal" density="compact">
            已保存。部分配置（如监听地址/端口）需要重启服务后生效。
          </v-alert>
        </div>
      </div>

      <div class="config-section-footer">
        <v-btn color="primary" :loading="saving" :disabled="!dirty" @click="save">保存</v-btn>
        <v-btn variant="text" :disabled="!dirty || saving" @click="reset">重置</v-btn>
        <v-btn
          v-if="(botId || endpoint) && hasOverride"
          variant="text"
          color="warning"
          :loading="resetting"
          :disabled="saving"
          @click="resetGlobal"
        >
          恢复全局
        </v-btn>
        <v-spacer />
        <slot name="actions" :values="values" />
      </div>
    </template>
  </v-card>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { apiDelete, apiGet, apiPut, ApiError } from '@/api/client'
import type { SectionSchema } from '@/stores/meta'
import { useMetaStore } from '@/stores/meta'
import { useUiStore } from '@/stores/ui'
import { cloneDeep } from '@/utils/schema'
import SchemaForm from '@/components/schema-form/SchemaForm.vue'

const props = withDefaults(
  defineProps<{
    sectionKey: string
    fieldSuggestions?: Record<
      string,
      Array<string | { title: string; value: string; subtitle?: string }>
    >
    includeFields?: string[]
    excludeFields?: string[]
    embedded?: boolean
    hideHeader?: boolean
    botId?: string
    endpoint?: string
    resetEndpoint?: string
  }>(),
  {
    fieldSuggestions: () => ({}),
    includeFields: undefined,
    excludeFields: () => [],
    embedded: false,
    hideHeader: false,
    botId: undefined,
    endpoint: undefined,
    resetEndpoint: undefined,
  },
)
const emit = defineEmits<{ (e: 'saved', values: Record<string, any>): void }>()

const meta = useMetaStore()
const ui = useUiStore()
const section = ref<SectionSchema | null>(null)
const original = ref<Record<string, any>>({})
const values = ref<Record<string, any>>({})
const loading = ref(true)
const saving = ref(false)
const resetting = ref(false)
const generalError = ref('')
const hasOverride = ref(false)
const fieldErrors = ref<Array<{ field: string; message: string }>>([])
const restartRequired = ref(false)

const dirty = computed(() => JSON.stringify(values.value) !== JSON.stringify(original.value))
const visibleFields = computed(() => {
  const fields = section.value?.fields || []
  const include = props.includeFields
  const exclude = new Set(props.excludeFields || [])
  return fields.filter((field) => {
    if (include && include.length && !include.includes(field.key)) return false
    if (exclude.has(field.key)) return false
    return true
  })
})

watch(values, () => {
  generalError.value = ''
})

function configEndpoint() {
  if (props.endpoint) return props.endpoint
  if (props.botId) return `/bot-agents/${encodeURIComponent(props.botId)}/config`
  return `/config/${props.sectionKey}`
}

function resetConfigEndpoint() {
  return props.resetEndpoint || configEndpoint()
}

async function load() {
  loading.value = true
  generalError.value = ''
  fieldErrors.value = []
  restartRequired.value = false
  try {
    await meta.ensureLoaded()
    const url = configEndpoint()
    const res = await apiGet<{
      section: SectionSchema
      values: Record<string, any>
      has_override?: boolean
    }>(url)
    section.value = res.section
    hasOverride.value = Boolean(res.has_override)
    original.value = cloneDeep(res.values)
    values.value = cloneDeep(res.values)
  } catch (err) {
    generalError.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  generalError.value = ''
  fieldErrors.value = []
  try {
    const url = configEndpoint()
    const res = await apiPut<{
      section: SectionSchema
      values: Record<string, any>
      restart_required?: boolean
      has_override?: boolean
    }>(url, values.value)
    original.value = cloneDeep(res.values)
    values.value = cloneDeep(res.values)
    if (typeof res.has_override === 'boolean') hasOverride.value = res.has_override
    restartRequired.value = Boolean(res.restart_required)
    ui.notify('配置已保存')
    emit('saved', values.value)
  } catch (err) {
    if (err instanceof ApiError && err.code === 'validation_error' && Array.isArray(err.details)) {
      fieldErrors.value = err.details as Array<{ field: string; message: string }>
      generalError.value = '配置校验失败，请检查标红字段'
    } else {
      generalError.value = err instanceof Error ? err.message : String(err)
    }
  } finally {
    saving.value = false
  }
}

function reset() {
  values.value = cloneDeep(original.value)
  fieldErrors.value = []
  generalError.value = ''
}

async function resetGlobal() {
  if (!props.botId && !props.endpoint) return
  resetting.value = true
  generalError.value = ''
  try {
    const res = await apiDelete<{
      section: SectionSchema
      values: Record<string, any>
      has_override?: boolean
    }>(resetConfigEndpoint())
    section.value = res.section
    hasOverride.value = Boolean(res.has_override)
    original.value = cloneDeep(res.values)
    values.value = cloneDeep(res.values)
    restartRequired.value = false
    ui.notify('已恢复为全局配置')
    emit('saved', values.value)
  } catch (err) {
    generalError.value = err instanceof Error ? err.message : String(err)
  } finally {
    resetting.value = false
  }
}

watch(
  () => [props.sectionKey, props.botId, props.endpoint],
  () => {
    void load()
  },
  { immediate: true },
)

defineExpose({ reload: load })
</script>
