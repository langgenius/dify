import { TZDate } from '@date-fns/tz'
import { formatDateValue, parseDateValue } from '../date-value'

it.each(['2025-02-30', '2025-02', '2025-2-03', '2025-02-03T00:00:00Z', '0000-01-01', '2025-13-01'])(
  'rejects noncanonical or impossible civil dates: %s',
  (value) => {
    expect(parseDateValue(value)).toBeNull()
  },
)

it.each(['2024-02-29', '2025-02-28', '0099-01-01'])(
  'roundtrips valid civil dates without native Date year coercion: %s',
  (value) => {
    expect(formatDateValue(parseDateValue(value)!)).toBe(value)
  },
)

it('parses a civil date as UTC midnight in a UTC-zoned date', () => {
  const date = parseDateValue('2011-12-30')

  expect(date).toBeInstanceOf(TZDate)
  expect((date as TZDate).timeZone).toBe('UTC')
  expect(date!.getTime()).toBe(Date.UTC(2011, 11, 30))
})

it('formats the calendar fields of the given date in its own time zone', () => {
  const instant = Date.UTC(2025, 0, 1, 20)

  expect(formatDateValue(new TZDate(instant, 'Asia/Shanghai'))).toBe('2025-01-02')
  expect(formatDateValue(new TZDate(instant, 'America/Los_Angeles'))).toBe('2025-01-01')
})
