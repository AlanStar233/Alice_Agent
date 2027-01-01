import axios, { type AxiosInstance } from 'axios'

export interface ApiErrorPayload {
  code: string
  message: string
  details?: unknown
}

export interface ApiEnvelope<T> {
  data: T
  error: ApiErrorPayload | null
}

export class ApiError extends Error {
  code: string
  status: number
  details?: unknown

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.message)
    this.status = status
    this.code = payload.code
    this.details = payload.details
  }
}

export const http: AxiosInstance = axios.create({
  baseURL: '/api/v1',
  withCredentials: true,
  timeout: 60000,
})

http.interceptors.response.use(
  (response) => {
    const payload = response.data as ApiEnvelope<unknown>
    if (payload && typeof payload === 'object' && 'error' in payload && payload.error) {
      return Promise.reject(
        new ApiError(response.status, payload.error as ApiErrorPayload),
      )
    }
    return payload && typeof payload === 'object' && 'data' in payload
      ? (payload.data as any)
      : response.data
  },
  (error) => {
    const response = error?.response
    if (response?.data?.error) {
      return Promise.reject(new ApiError(response.status, response.data.error))
    }
    return Promise.reject(
      new ApiError(response?.status || 0, {
        code: 'network_error',
        message: error?.message || '网络请求失败',
      }),
    )
  },
)

export async function apiGet<T>(url: string, params?: Record<string, unknown>): Promise<T> {
  return (await http.get(url, { params })) as unknown as T
}

export async function apiPost<T>(url: string, body?: unknown): Promise<T> {
  return (await http.post(url, body)) as unknown as T
}

export async function apiPut<T>(url: string, body?: unknown): Promise<T> {
  return (await http.put(url, body)) as unknown as T
}

export async function apiPatch<T>(url: string, body?: unknown): Promise<T> {
  return (await http.patch(url, body)) as unknown as T
}

export async function apiDelete<T>(url: string): Promise<T> {
  return (await http.delete(url)) as unknown as T
}
