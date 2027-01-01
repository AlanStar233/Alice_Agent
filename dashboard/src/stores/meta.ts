import { defineStore } from 'pinia'
import { apiGet } from '@/api/client'

export interface FieldOption {
  value: string | number | boolean
  label: string
}

export interface FieldSchema {
  key: string
  type: string
  label: string
  description?: string
  default?: unknown
  options?: FieldOption[]
  condition?: Record<string, unknown> | null
  secret?: boolean
  hot_reload?: boolean
  advanced?: boolean
  required?: boolean
  minimum?: number | null
  maximum?: number | null
  item_type?: string | null
  item_fields?: FieldSchema[] | null
  placeholder?: string
}

export interface SectionSchema {
  key: string
  label: string
  description?: string
  hot_reload: boolean
  fields: FieldSchema[]
}

export interface AdapterMeta {
  type: string
  name: string
  description: string
  fields: FieldSchema[]
  meta: Record<string, unknown>
}

export const useMetaStore = defineStore('meta', {
  state: () => ({
    schemas: {} as Record<string, SectionSchema>,
    adapters: [] as AdapterMeta[],
    loaded: false,
  }),
  actions: {
    async ensureLoaded() {
      if (this.loaded) return
      const [schemas, adapters] = await Promise.all([
        apiGet<Record<string, SectionSchema>>('/meta/config-schema'),
        apiGet<AdapterMeta[]>('/meta/adapters'),
      ])
      this.schemas = schemas
      this.adapters = adapters
      this.loaded = true
    },
    async reload() {
      this.loaded = false
      await this.ensureLoaded()
    },
  },
})
