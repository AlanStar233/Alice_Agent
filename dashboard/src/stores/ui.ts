import { defineStore } from 'pinia'
import { apiGet } from '@/api/client'
import type { NumberGrouping } from '@/utils/number'

const THEME_KEY = 'alice_agent:ui_theme'

export const useUiStore = defineStore('ui', {
  state: () => ({
    theme: (typeof localStorage !== 'undefined' && localStorage.getItem(THEME_KEY)) || 'AliceTheme',
    numberGrouping: 'cn' as NumberGrouping,
    snackbar: {
      show: false,
      message: '',
      color: 'success',
    },
  }),
  actions: {
    notify(message: string, color = 'success') {
      this.snackbar = { show: true, message, color }
    },
    toggleTheme() {
      this.theme = this.theme === 'AliceThemeDark' ? 'AliceTheme' : 'AliceThemeDark'
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(THEME_KEY, this.theme)
      }
    },
    async loadDisplaySettings() {
      try {
        const res = await apiGet<{ values?: { number_grouping?: NumberGrouping } }>('/config/display')
        const grouping = res.values?.number_grouping
        if (grouping === 'cn' || grouping === 'western' || grouping === 'none') {
          this.numberGrouping = grouping
        }
      } catch {
        // Keep the default grouping if the config cannot be loaded yet.
      }
    },
  },
})
