<template>
  <div class="schema-form">
    <SchemaField
      v-for="field in visibleFields"
      :key="field.key"
      :field="field"
      :scope="modelValue"
      :model-value="getPath(modelValue, field.key)"
      :errors="errors"
      :path-prefix="`${pathPrefix}${field.key}`"
      :suggestions="fieldSuggestions?.[field.key]"
      @update:model-value="(val: any) => updateField(field.key, val)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { FieldSchema } from '@/stores/meta'
import { cloneDeep, conditionVisible, getPath, setPath } from '@/utils/schema'
import SchemaField from './SchemaField.vue'

const props = withDefaults(
  defineProps<{
    fields: FieldSchema[]
    modelValue: Record<string, any>
    errors?: Array<{ field: string; message: string }>
    pathPrefix?: string
    showAdvanced?: boolean
    fieldSuggestions?: Record<
      string,
      Array<string | { title: string; value: string; subtitle?: string }>
    >
  }>(),
  { errors: () => [], pathPrefix: '', showAdvanced: true, fieldSuggestions: () => ({}) },
)

const emit = defineEmits<{ (e: 'update:modelValue', value: Record<string, any>): void }>()

const visibleFields = computed(() =>
  props.fields.filter((field) => {
    if (field.advanced && !props.showAdvanced) return false
    return conditionVisible(field.condition, props.modelValue)
  }),
)

function updateField(key: string, value: any) {
  const next = cloneDeep(props.modelValue || {})
  emit('update:modelValue', setPath(next, key, value))
}
</script>
