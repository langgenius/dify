import type { LogExportStatus } from '@dify/contracts/api/console/apps/types.gen'

export function inclusiveAgentLogEnd(end: string | null) {
  if (!end) return end
  // Agent queries use an exclusive end at minute precision.
  const time = Date.parse(end)
  return Number.isNaN(time) ? end : new Date(time - 60_000).toISOString()
}

export function formatLocalizedDateTime(
  value: string,
  locale: string,
  timezone: string,
  dateStyle: 'medium' | 'short' = 'medium',
) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale, {
    dateStyle,
    timeStyle: 'short',
    timeZone: timezone,
  }).format(date)
}

export function isLogExportActive(status: LogExportStatus | undefined) {
  return status === 'pending' || status === 'processing'
}

export function addId(ids: ReadonlySet<string>, id: string): ReadonlySet<string> {
  if (ids.has(id)) return ids
  const next = new Set(ids)
  next.add(id)
  return next
}

export function removeId(ids: ReadonlySet<string>, id: string): ReadonlySet<string> {
  if (!ids.has(id)) return ids
  const next = new Set(ids)
  next.delete(id)
  return next
}
