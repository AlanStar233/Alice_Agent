function pad(value: number, length = 2): string {
  return String(value).padStart(length, '0')
}

/** Format Unix seconds timestamp as `YYYY-MM-DD HH:mm:ss` (local time). */
export function formatDateTime(ts?: number | null): string {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

/** Format Unix seconds timestamp as `YYYY-MM-DD HH:mm:ss.mmm` (local time). */
export function formatDateTimeMs(ts?: number | null): string {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return `${formatDateTime(ts)}.${pad(d.getMilliseconds(), 3)}`
}

/** Format Unix seconds timestamp as `HH:mm:ss` (local time). */
export function formatTimeOnly(ts?: number | null): string {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

/** Format Unix seconds timestamp as `HH:mm:ss.mmm` (local time). */
export function formatTimeOnlyMs(ts?: number | null): string {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return `${formatTimeOnly(ts)}.${pad(d.getMilliseconds(), 3)}`
}
