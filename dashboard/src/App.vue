<template>
  <v-app :theme="ui.theme">
    <router-view />
    <v-snackbar v-model="ui.snackbar.show" :color="ui.snackbar.color" :timeout="3500">
      <div class="app-snackbar-message">
        <v-icon size="18">
          {{
            ui.snackbar.color === 'error'
              ? 'mdi-alert-circle-outline'
              : ui.snackbar.color === 'warning'
                ? 'mdi-alert-outline'
                : 'mdi-check-circle-outline'
          }}
        </v-icon>
        <span>{{ ui.snackbar.message }}</span>
      </div>
      <template #actions>
        <v-btn variant="text" @click="ui.snackbar.show = false">关闭</v-btn>
      </template>
    </v-snackbar>
  </v-app>
</template>

<script setup lang="ts">
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()
</script>
