export function getPath(obj: any, path: string, fallback?: any): any {
  if (!path) return fallback
  let cur = obj
  for (const part of path.split('.')) {
    if (cur === null || cur === undefined || typeof cur !== 'object' || !(part in cur)) {
      return fallback
    }
    cur = cur[part]
  }
  return cur
}

export function setPath(obj: any, path: string, value: any): any {
  const clone = Array.isArray(obj) ? [...obj] : { ...(obj || {}) }
  const parts = path.split('.')
  let cur = clone
  for (let i = 0; i < parts.length - 1; i++) {
    const part = parts[i]
    const next = cur[part]
    cur[part] = next && typeof next === 'object' ? (Array.isArray(next) ? [...next] : { ...next }) : {}
    cur = cur[part]
  }
  cur[parts[parts.length - 1]] = value
  return clone
}

export function cloneDeep<T>(value: T): T {
  return JSON.parse(JSON.stringify(value ?? null))
}

export function conditionVisible(
  condition: Record<string, unknown> | null | undefined,
  scope: Record<string, any> | undefined,
): boolean {
  if (!condition || !scope) return true
  return Object.entries(condition).every(([key, expected]) => {
    const actual = getPath(scope, key)
    if (Array.isArray(expected)) return expected.includes(actual)
    return actual === expected
  })
}
