import { creditBounds, validateRange } from '../dates'

describe('inclusive credit ledger periods', () => {
  it('omits unbounded filters and counts the current civil day across month and year changes', () => {
    expect(creditBounds({ kind: 'allTime' }, 'UTC', '2026-01-02')).toEqual({})
    expect(creditBounds({ kind: 'today' }, 'Asia/Shanghai', '2026-01-02')).toEqual({
      start_time: '2026-01-01T16:00:00.000Z',
      end_time: '2026-01-02T15:59:59.999999Z',
    })
    expect(creditBounds({ kind: 'last7Days' }, 'UTC', '2026-01-02').start_time).toBe(
      '2025-12-27T00:00:00.000Z',
    )
    expect(creditBounds({ kind: 'last30Days' }, 'UTC', '2026-01-02').start_time).toBe(
      '2025-12-04T00:00:00.000Z',
    )
  })

  it.each([
    ['2026-03-08', '2026-03-08T05:00:00.000Z', '2026-03-09T03:59:59.999999Z'],
    ['2026-11-01', '2026-11-01T04:00:00.000Z', '2026-11-02T04:59:59.999999Z'],
  ])('includes the full local day on %s', (day, start, end) => {
    expect(creditBounds({ kind: 'custom', start: day, end: day }, 'America/New_York', day)).toEqual(
      { start_time: start, end_time: end },
    )
  })

  it('requires both inputs and permits today and same-day periods', () => {
    const today = '2026-12-01'
    expect(validateRange('', today, today)).toBe('hostedCredits.required')
    expect(validateRange(today, '', today)).toBe('hostedCredits.required')
    expect(validateRange(today, '2026-11-30', today)).toBe('hostedCredits.reversed')
    expect(validateRange(today, '2026-12-02', today)).toBe('hostedCredits.future')
    expect(validateRange(today, today, today)).toBeNull()
  })
})
