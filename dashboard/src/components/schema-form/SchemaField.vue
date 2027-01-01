<template>
  <div
    v-if="visible"
    class="schema-field"
    :class="{
      'config-row': !isBlock,
      'schema-field--block': isBlock,
      'schema-field--nested': isNested,
    }"
  >
    <!-- Inline rows (labels on the left, control on the right), AstrBot config style -->
    <template v-if="!isBlock">
      <div class="property-info">
        <div class="property-name">
          {{ field.label }}
          <span v-if="field.required" class="property-required">*</span>
        </div>
        <div v-if="field.description" class="property-hint">{{ field.description }}</div>
      </div>
      <div class="config-input" :class="{ 'config-input--switch': field.type === 'bool' }">
        <template v-if="field.type === 'bool'">
          <v-switch
            :model-value="Boolean(modelValue)"
            hide-details
            @update:model-value="emitValue(Boolean($event))"
          />
        </template>

        <template v-else-if="field.type === 'select'">
          <v-select
            :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
            :model-value="modelValue"
            :items="selectItems"
            :placeholder="field.placeholder"
            :error-messages="errorMessages"
            hide-details="auto"
            clearable
            @update:model-value="emitValue($event)"
          />
        </template>

        <template v-else-if="field.type === 'int' || field.type === 'float'">
          <v-text-field
            :model-value="modelValue"
            type="number"
            :placeholder="field.placeholder"
            :error-messages="errorMessages"
            :min="field.minimum ?? undefined"
            :max="field.maximum ?? undefined"
            hide-details="auto"
            @update:model-value="emitNumber($event)"
          />
        </template>

        <template v-else-if="field.type === 'secret'">
          <v-text-field
            :model-value="modelValue ?? ''"
            type="password"
            :placeholder="field.secret ? '••••••••' : field.placeholder"
            :error-messages="errorMessages"
            hide-details="auto"
            @update:model-value="emitValue($event)"
          />
        </template>

        <template v-else-if="field.type === 'list'">
          <v-combobox
            :model-value="arrayValue"
            :items="normalizedSuggestions"
            item-title="title"
            item-value="value"
            :return-object="false"
            :placeholder="`选择或输入${field.label}`"
            :menu-props="{ contentClass: 'schema-list-dropdown' }"
            class="schema-list-combobox"
            multiple
            chips
            closable-chips
            density="compact"
            variant="outlined"
            hide-details="auto"
            @update:model-value="(val: unknown) => emitValue(Array.isArray(val) ? val : [])"
          >
            <template #item="{ props: itemProps, item }">
              <v-list-item
                v-bind="itemProps"
                :title="item.raw.title"
                :subtitle="item.raw.subtitle || ''"
              />
            </template>
            <template #no-data>
              <v-list-item title="使用输入的自定义条目" subtitle="无需在下拉列表中存在" />
            </template>
          </v-combobox>
        </template>

        <template v-else>
          <v-combobox
            v-if="props.suggestions !== undefined"
            :model-value="modelValue ?? ''"
            :items="normalizedSuggestions"
            item-title="title"
            item-value="value"
            :return-object="false"
            :placeholder="field.placeholder"
            :error-messages="errorMessages"
            :required="field.required"
            :menu-props="{ contentClass: 'schema-list-dropdown' }"
            density="compact"
            variant="outlined"
            hide-details="auto"
            clearable
            @update:model-value="emitValue($event ?? '')"
          >
            <template #item="{ props: itemProps, item }">
              <v-list-item
                v-bind="itemProps"
                :title="item.raw.title"
                :subtitle="item.raw.subtitle || ''"
              />
            </template>
            <template #no-data>
              <v-list-item title="使用输入的自定义值" subtitle="可直接输入模型 ID" />
            </template>
          </v-combobox>
          <v-text-field
            v-else
            :model-value="modelValue ?? ''"
            :placeholder="field.placeholder"
            :error-messages="errorMessages"
            :required="field.required"
            hide-details="auto"
            @update:model-value="emitValue($event)"
          />
        </template>
      </div>
    </template>

    <!-- Stacked blocks: textarea / repeaters / dict -->
    <template v-else>
      <div class="d-flex align-start justify-space-between gap-3 mb-2">
        <div class="property-info" style="padding-right: 0">
          <div class="property-name">
            {{ field.label }}
            <span v-if="field.required" class="property-required">*</span>
          </div>
          <div v-if="field.description" class="property-hint">{{ field.description }}</div>
          <div v-if="errorMessages.length" class="property-hint text-error">
            {{ errorMessages[0] }}
          </div>
        </div>
        <v-btn
          v-if="field.type === 'list' && field.item_fields && field.item_fields.length"
          size="small"
          variant="tonal"
          color="primary"
          prepend-icon="mdi-plus"
          @click="addItem"
        >
          添加
        </v-btn>
      </div>

      <template v-if="field.type === 'textarea'">
        <v-textarea
          :model-value="modelValue ?? ''"
          :placeholder="field.placeholder"
          rows="4"
          auto-grow
          hide-details="auto"
          @update:model-value="emitValue($event)"
        />
      </template>

      <template v-else-if="field.type === 'list' && field.item_fields && field.item_fields.length">
        <v-card
          v-for="(item, idx) in arrayValue"
          :key="idx"
          variant="outlined"
          class="pa-2 px-3 mb-2"
          rounded="lg"
        >
          <div class="d-flex justify-space-between align-center mb-1">
            <span class="text-caption muted">#{{ idx + 1 }}</span>
            <v-btn
              size="x-small"
              variant="text"
              color="error"
              icon="mdi-delete-outline"
              title="删除"
              @click="removeItem(idx)"
            />
          </div>
          <SchemaField
            v-for="sub in field.item_fields"
            :key="sub.key"
            :field="sub"
            :scope="item"
            :model-value="getPath(item, sub.key)"
            :errors="errors"
            :path-prefix="`${pathPrefix}[${idx}].`"
            @update:model-value="(val: any) => updateItemField(idx, sub.key, val)"
          />
        </v-card>
        <div v-if="!arrayValue.length" class="text-caption muted py-1">暂无条目</div>
      </template>

      <template v-else-if="field.type === 'dict'">
        <div v-for="(pair, idx) in dictPairs" :key="idx" class="d-flex ga-2 mb-2">
          <v-text-field
            :model-value="pair.key"
            placeholder="Key"
            density="compact"
            hide-details
            @update:model-value="(val: string) => updateDictKey(idx, val)"
          />
          <v-text-field
            :model-value="pair.value"
            placeholder="Value"
            density="compact"
            hide-details
            @update:model-value="(val: string) => updateDictValue(idx, val)"
          />
          <v-btn
            variant="text"
            color="error"
            icon="mdi-delete-outline"
            title="删除"
            @click="removeDictRow(idx)"
          />
        </div>
        <v-btn size="small" variant="tonal" prepend-icon="mdi-plus" @click="addDictRow">
          添加键值
        </v-btn>
      </template>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { FieldSchema } from '@/stores/meta'
import { cloneDeep, conditionVisible, getPath, setPath } from '@/utils/schema'

const props = defineProps<{
  field: FieldSchema
  modelValue: unknown
  scope?: Record<string, any>
  errors?: Array<{ field: string; message: string }>
  pathPrefix?: string
  suggestions?: Array<string | { title: string; value: string; subtitle?: string }>
}>()

const emit = defineEmits<{ (e: 'update:modelValue', value: any): void }>()

const visible = computed(() => conditionVisible(props.field.condition, props.scope))
const isBlock = computed(
  () =>
    props.field.type === 'textarea' ||
    (props.field.type === 'list' && Boolean(props.field.item_fields?.length)) ||
    props.field.type === 'dict',
)
const isNested = computed(() => (props.pathPrefix || '').includes('['))

const selectItems = computed(() =>
  (props.field.options || []).map((opt) => ({ title: opt.label, value: opt.value })),
)

const normalizedSuggestions = computed(() =>
  (props.suggestions || []).map((item) =>
    typeof item === 'string' ? { title: item, value: item, subtitle: '' } : item,
  ),
)

const errorMessages = computed(() => {
  const prefix = props.pathPrefix || ''
  const fullPath = prefix.endsWith('.') ? `${prefix}${props.field.key}` : prefix
  return (props.errors || [])
    .filter((err) => err.field === fullPath || err.field === `${fullPath}[0]`)
    .map((err) => err.message)
})

const arrayValue = computed<any[]>(() => {
  const value = props.modelValue
  return Array.isArray(value) ? value : []
})

const dictPairs = computed<Array<{ key: string; value: any }>>(() => {
  const value = props.modelValue
  if (!value || typeof value !== 'object' || Array.isArray(value)) return []
  return Object.entries(value).map(([key, val]) => ({ key, value: val }))
})

function emitValue(value: any) {
  emit('update:modelValue', value)
}

function emitNumber(value: string) {
  if (value === '' || value === null || value === undefined) {
    emitValue(null)
    return
  }
  const num = Number(value)
  emitValue(Number.isNaN(num) ? null : props.field.type === 'int' ? Math.trunc(num) : num)
}

function addItem() {
  const template: Record<string, any> = {}
  for (const sub of props.field.item_fields || []) {
    template[sub.key] =
      sub.default !== undefined ? cloneDeep(sub.default) : defaultValueFor(sub)
  }
  emitValue([...arrayValue.value, template])
}

function defaultValueFor(field: FieldSchema) {
  if (field.type === 'bool') return false
  if (field.type === 'int' || field.type === 'float') return 0
  if (field.type === 'list') return []
  if (field.type === 'dict') return {}
  return ''
}

function removeItem(idx: number) {
  const next = [...arrayValue.value]
  next.splice(idx, 1)
  emitValue(next)
}

function updateItemField(idx: number, key: string, value: any) {
  const next = [...arrayValue.value]
  next[idx] = setPath(next[idx] || {}, key, value)
  emitValue(next)
}

function updateDictKey(idx: number, newKey: string) {
  const oldPairs = dictPairs.value
  const next: Record<string, any> = {}
  oldPairs.forEach((pair, i) => {
    next[i === idx ? newKey : pair.key] = pair.value
  })
  emitValue(next)
}

function updateDictValue(idx: number, newValue: string) {
  const oldPairs = dictPairs.value
  const next: Record<string, any> = {}
  oldPairs.forEach((pair, i) => {
    next[pair.key] = i === idx ? newValue : pair.value
  })
  emitValue(next)
}

function addDictRow() {
  const pairs = dictPairs.value
  const next: Record<string, any> = {}
  let key = 'new_key'
  let idx = 1
  while (pairs.some((pair) => pair.key === key)) {
    key = `new_key_${idx++}`
  }
  pairs.forEach((pair) => {
    next[pair.key] = pair.value
  })
  next[key] = ''
  emitValue(next)
}

function removeDictRow(idx: number) {
  const next: Record<string, any> = {}
  dictPairs.value.forEach((pair, i) => {
    if (i !== idx) next[pair.key] = pair.value
  })
  emitValue(next)
}
</script>
