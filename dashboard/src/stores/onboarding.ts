import { defineStore } from 'pinia'
import { apiGet } from '@/api/client'

export interface OnboardingCheck {
  id: string
  label: string
  ready: boolean
  optional: boolean
  detail: string
}

export interface OnboardingStatus {
  admin_ready: boolean
  model_ready: boolean
  bot_ready: boolean
  webchat_ready: boolean
  minimum_ready: boolean
  providers: {
    sources: number
    chat_models: number
    default_model: string
    default_valid: boolean
    available_models: Array<{
      id: string
      model: string
      provider_source_id: string
    }>
  }
  bots: {
    total: number
    enabled: number
    online: number
    items: Array<{ id: string; name: string; type: string; enable: boolean }>
  }
  checks: OnboardingCheck[]
  data_dir: string
  config_path: string
}

function emptyStatus(): OnboardingStatus {
  return {
    admin_ready: false,
    model_ready: false,
    bot_ready: false,
    webchat_ready: false,
    minimum_ready: false,
    providers: {
      sources: 0,
      chat_models: 0,
      default_model: '',
      default_valid: false,
      available_models: [],
    },
    bots: { total: 0, enabled: 0, online: 0, items: [] },
    checks: [],
    data_dir: '',
    config_path: '',
  }
}

export const useOnboardingStore = defineStore('onboarding', {
  state: () => ({
    loaded: false,
    loading: false,
    status: emptyStatus(),
  }),
  getters: {
    minimumReady: (state) => Boolean(state.status.minimum_ready),
  },
  actions: {
    async ensureLoaded(force = false) {
      if (this.loaded && !force) return this.status
      this.loading = true
      try {
        this.status = await apiGet<OnboardingStatus>('/onboarding/status')
        this.loaded = true
        return this.status
      } finally {
        this.loading = false
      }
    },
    async refresh() {
      return this.ensureLoaded(true)
    },
    reset() {
      this.loaded = false
      this.status = emptyStatus()
    },
  },
})
