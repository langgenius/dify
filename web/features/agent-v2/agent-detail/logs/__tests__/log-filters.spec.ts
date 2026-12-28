// @vitest-environment node

import { defaultAgentLogFilters, toAgentLogQuery } from '../log-filters'

describe('toAgentLogQuery', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-18T20:15:00Z'))
  })

  afterEach(() => vi.useRealTimers())

  it('generates offset-free Agent bounds in the account timezone and respects anchored time', () => {
    const anchoredAt = Date.now()
    expect(toAgentLogQuery(defaultAgentLogFilters, 'UTC')).toEqual({
      start: '2026-11-11 20:15',
      end: '2026-11-18 20:16',
    })
    expect(toAgentLogQuery(defaultAgentLogFilters, 'Asia/Shanghai')).toEqual({
      start: '2026-11-12 04:15',
      end: '2026-11-19 04:16',
    })
    vi.setSystemTime(new Date('2026-11-18T20:19:00Z'))
    expect(toAgentLogQuery(defaultAgentLogFilters, 'UTC', anchoredAt)).toEqual({
      start: '2026-11-11 20:15',
      end: '2026-11-18 20:16',
    })
  })

  it('includes the full selected custom day using an exclusive next-day end', () => {
    expect(
      toAgentLogQuery(
        {
          ...defaultAgentLogFilters,
          period: 'custom',
          customRange: { start: '2026-03-08', end: '2026-03-08' },
        },
        'America/Los_Angeles',
      ),
    ).toEqual({
      start: '2026-03-08 00:00',
      end: '2026-03-09 00:00',
    })
  })
})
