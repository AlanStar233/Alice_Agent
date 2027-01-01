<template>
  <div
    class="adapter-logo"
    :style="{
      width: `${size}px`,
      height: `${size}px`,
      borderRadius: `${Math.max(8, Math.round(size * 0.28))}px`,
    }"
  >
    <img v-if="logo" :src="logo" :alt="type || 'Adapter'" />
    <v-icon v-else :size="Math.round(size * 0.55)" color="primary">
      {{ fallbackIcon }}
    </v-icon>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { adapterFallbackIcon, adapterLogo } from '@/utils/adapter'

const props = withDefaults(defineProps<{ type?: string; size?: number }>(), {
  type: '',
  size: 36,
})

const logo = computed(() => adapterLogo(props.type))
const fallbackIcon = computed(() => adapterFallbackIcon(props.type))
</script>

<style scoped>
.adapter-logo {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  overflow: hidden;
  background: rgba(var(--v-theme-on-surface), 0.05);
}
.adapter-logo img {
  display: block;
  width: 84%;
  height: 84%;
  object-fit: contain;
}
</style>
