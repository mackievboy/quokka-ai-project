export const LOCAL_HISTORY_LIMIT = 8

export function addRecentValue(current: readonly string[], raw: string): string[] {
  const value = raw.trim()
  if (!value || Array.from(value).length > 100) return [...current]
  return [value, ...current.filter((item) => item !== value)].slice(0, LOCAL_HISTORY_LIMIT)
}

export function removeRecentValue(current: readonly string[], target: string): string[] {
  return current.filter((item) => item !== target)
}

export function readLocalStringList(raw: string | null, limit = LOCAL_HISTORY_LIMIT): string[] | null {
  if (raw === null) return null
  try {
    const value: unknown = JSON.parse(raw)
    if (!Array.isArray(value)) return null
    return value.filter((item): item is string => typeof item === 'string' && item.length > 0 && item.length <= 100).slice(0, limit)
  } catch { return null }
}
