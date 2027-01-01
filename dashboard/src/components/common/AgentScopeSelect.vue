<template>
  <div class="agent-scope">
    <div class="property-info">
      <div class="property-name">{{ title }}</div>
      <div class="property-hint">{{ hint }}</div>
    </div>
    <div class="agent-scope-select">
      <v-select
        :model-value="modelValue"
        :items="items"
        :loading="loading"
        item-title="title"
        item-value="value"
        :menu-props="{ contentClass: 'alice-dropdown-fixed' }"
        hide-details
        @update:model-value="onChange"
      >
        <template #item="{ props: itemProps, item }">
          <v-list-item
            v-bind="itemProps"
            :title="item.raw.title"
            :subtitle="item.raw.subtitle"
          />
        </template>
        <template #selection="{ item }">
          <span class="font-weight-medium">{{ item.raw.title }}</span>
        </template>
      </v-select>
    </div>
  </div>
</template>

<script setup lang="ts">
export interface ScopeOption {
  title: string
  value: string
  subtitle?: string
}

const props = withDefaults(
  defineProps<{
    modelValue: string
    items: ScopeOption[]
    loading?: boolean
    title?: string
    hint?: string
  }>(),
  {
    loading: false,
    title: '策略配置范围',
    hint: '',
  },
)
const emit = defineEmits<{ (e: 'update:modelValue', value: string): void }>()

function onChange(value: unknown) {
  emit('update:modelValue', String(value ?? ''))
}
</script>

<style scoped>
.agent-scope {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 18px 22px;
  margin-bottom: 14px;
  border: 1px solid var(--alice-border);
  border-radius: var(--alice-radius-card);
  background: rgb(var(--v-theme-surface));
}
.agent-scope .property-info {
  max-width: 760px;
}
.agent-scope .property-name {
  margin: 0 0 6px;
  color: rgb(var(--v-theme-on-surface));
  font-size: 1.05rem;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: -0.01em;
}
.agent-scope .property-hint {
  max-width: 860px;
  color: var(--alice-muted);
  font-size: 0.82rem;
  line-height: 1.65;
}
.agent-scope-select {
  width: 360px;
  flex-shrink: 0;
}
@media (max-width: 900px) {
  .agent-scope {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }
  .agent-scope-select {
    width: 100%;
  }
}
</style>
