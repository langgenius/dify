// @vitest-environment node

import { toLogFilters } from '../log-filters'

describe('toLogFilters', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-18T20:15:00Z'))
  })

  afterEach(() => vi.useRealTimers())

  it('uses the account day and calendar month for Conversation and Completion', () => {
    expect(toLogFilters({ period: '1' }, 'unrestricted', 'UTC')).toEqual({
      start: '2026-11-18 00:00',
      end: '2026-11-18 23:59',
    })
    expect(toLogFilters({ period: '6' }, 'unrestricted', 'Asia/Shanghai')).toEqual({
      start: '2026-11-01 00:00',
      end: '2026-11-19 23:59',
    })
  })

  it('includes the full selected custom day in the account timezone', () => {
    expect(
      toLogFilters(
        {
          period: 'custom',
          customRange: { start: '2026-03-08', end: '2026-03-08' },
        },
        'unrestricted',
        'America/Los_Angeles',
      ),
    ).toEqual({
      start: '2026-03-08 00:00',
      end: '2026-03-08 23:59',
    })
  })

  it.each(['sandbox', 'pending'] as const)(
    'falls back to Today for a saved custom range while plan is %s',
    (plan) => {
      expect(
        toLogFilters(
          {
            period: 'custom',
            customRange: { start: '2026-10-01', end: '2026-11-08' },
          },
          plan,
          'Asia/Shanghai',
        ),
      ).toEqual({
        start: '2026-11-19 00:00',
        end: '2026-11-19 23:59',
      })
    },
  )
})
