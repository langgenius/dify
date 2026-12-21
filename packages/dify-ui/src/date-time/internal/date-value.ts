import { TZDate } from '@date-fns/tz'

function parseDateValue(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return null
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const date = new Date(0)
  date.setUTCFullYear(year, month - 1, day)
  if (
    year === 0 ||
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  )
    return null
  return new TZDate(date.getTime(), 'UTC')
}

function formatDateValue(date: Date): string {
  return [
    String(date.getFullYear()).padStart(4, '0'),
    String(date.getMonth() + 1).padStart(2, '0'),
    String(date.getDate()).padStart(2, '0'),
  ].join('-')
}

function requireDateValue(value: string | null): Date | null {
  if (value === null) return null
  const date = parseDateValue(value)
  if (!date) throw new RangeError(`Invalid calendar date: ${value}`)
  return date
}

function getInitialMonth(date: string, minDate?: string, maxDate?: string): string {
  const visibleDate =
    minDate && date < minDate ? minDate : maxDate && date > maxDate ? maxDate : date
  return `${visibleDate.slice(0, 7)}-01`
}

export { formatDateValue, getInitialMonth, parseDateValue, requireDateValue }
