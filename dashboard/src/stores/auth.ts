import { defineStore } from 'pinia'
import { apiGet, apiPost } from '@/api/client'
import { useOnboardingStore } from '@/stores/onboarding'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    loaded: false,
    initialized: false,
    username: 'admin',
    authenticated: false,
  }),
  actions: {
    async fetchStatus() {
      const status = await apiGet<{ initialized: boolean; username: string }>('/auth/status')
      this.initialized = status.initialized
      this.username = status.username
      this.loaded = true
      return status
    },
    async fetchMe() {
      try {
        const me = await apiGet<{ username: string }>('/auth/me')
        this.authenticated = true
        this.username = me.username
        return true
      } catch {
        this.authenticated = false
        return false
      }
    },
    async ensureLoaded() {
      if (!this.loaded) {
        await this.fetchStatus()
      }
      if (this.initialized && !this.authenticated) {
        await this.fetchMe()
      }
    },
    async setup(password: string) {
      await apiPost('/auth/setup', { password })
      this.initialized = true
      this.authenticated = true
    },
    async login(username: string, password: string) {
      await apiPost('/auth/login', { username, password })
      this.username = username
      this.authenticated = true
    },
    async logout() {
      try {
        await apiPost('/auth/logout')
      } finally {
        this.authenticated = false
        useOnboardingStore().reset()
      }
    },
  },
})
