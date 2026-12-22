import dayjs from 'dayjs'
import timezone from 'dayjs/plugin/timezone'
import utc from 'dayjs/plugin/utc'

dayjs.extend(utc)
dayjs.extend(timezone)

export type CreditPeriod =
  | { kind: 'allTime' | 'today' | 'last7Days' | 'last30Days' }
  | { kind: 'custom'; start: string; end: string }

export function validateRange(start: string, end: string, today: string) {
  if (!start || !end) return 'hostedCredits.required'
  if (start > end) return 'hostedCredits.reversed'
  if (end > today) return 'hostedCredits.future'
  return null
}

export function creditBounds(period: CreditPeriod, zone: string, today: string) {
  if (period.kind === 'allTime') return {}
  const daysBefore = period.kind === 'last30Days' ? 29 : period.kind === 'last7Days' ? 6 : 0
  const start =
    period.kind === 'custom'
      ? period.start
      : dayjs.utc(today).subtract(daysBefore, 'day').format('YYYY-MM-DD')
  const end = period.kind === 'custom' ? period.end : today
  // Resolve each civil midnight separately: local days can be 23 or 25 hours.
  const tomorrow = dayjs.utc(end).add(1, 'day').format('YYYY-MM-DD')
  return {
    start_time: dayjs.tz(start, zone).toISOString(),
    // Billing's inclusive upper bound has microsecond precision.
    end_time: dayjs.tz(tomorrow, zone).subtract(1, 'ms').toISOString().replace('.999Z', '.999999Z'),
  }
}
