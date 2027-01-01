<template>
  <v-dialog
    :model-value="modelValue"
    max-width="440"
    @update:model-value="(value: boolean) => emit('update:modelValue', value)"
  >
    <v-card class="pa-6">
      <div class="text-h6 font-weight-semibold mb-2">{{ title || '确认操作' }}</div>
      <div class="text-body-2 muted mb-2">{{ message }}</div>
      <div v-if="detail" class="confirm-detail mono mb-4">{{ detail }}</div>
      <div v-else class="mb-4" />
      <div class="d-flex justify-end ga-2">
        <v-btn variant="text" :disabled="loading" @click="emit('update:modelValue', false)">
          {{ cancelText || '取消' }}
        </v-btn>
        <v-btn :color="color || 'error'" :loading="loading" @click="emit('confirm')">
          {{ confirmText || '确认删除' }}
        </v-btn>
      </div>
    </v-card>
  </v-dialog>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue: boolean
    title?: string
    message: string
    detail?: string
    cancelText?: string
    confirmText?: string
    color?: string
    loading?: boolean
  }>(),
  {
    title: '确认操作',
    detail: '',
    cancelText: '取消',
    confirmText: '确认删除',
    color: 'error',
    loading: false,
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'confirm'): void
}>()
</script>

<style scoped>
.confirm-detail {
  padding: 8px 10px;
  border: 1px solid var(--alice-border);
  border-radius: 10px;
  background: rgba(var(--v-theme-on-surface), 0.03);
  color: var(--alice-muted);
  font-size: 12px;
  word-break: break-all;
}
</style>
