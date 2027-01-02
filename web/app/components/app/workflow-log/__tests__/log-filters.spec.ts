// @vitest-environment node

import { toWorkflowLogFilters } from '../log-filters'

describe('toWorkflowLogFilters', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-18T20:15:00Z'))
  })

  afterEach(() => vi.useRealTimers())

  it('serializes Workflow account-day bounds as UTC across daylight saving changes', () => {
    expect(toWorkflowLogFilters({ period: '1' }, 'unrestricted', 'UTC')).toEqual({
      created_at__after: '2026-11-18T00:00:00Z',
      created_at__before: '2026-11-18T23:59:59.999999Z',
    })
    expect(toWorkflowLogFilters({ period: '1' }, 'unrestricted', 'Asia/Shanghai')).toEqual({
      created_at__after: '2026-11-18T16:00:00Z',
      created_at__before: '2026-11-19T15:59:59.999999Z',
    })
    vi.setSystemTime(new Date('2026-03-08T18:00:00Z'))
    expect(toWorkflowLogFilters({ period: '1' }, 'unrestricted', 'America/Los_Angeles')).toEqual({
      created_at__after: '2026-03-08T08:00:00Z',
      created_at__before: '2026-03-09T06:59:59.999999Z',
    })
  })

  it('includes the full selected custom day in UTC', () => {
    expect(
      toWorkflowLogFilters(
        {
          period: 'custom',
          customRange: { start: '2026-03-08', end: '2026-03-08' },
        },
        'unrestricted',
        'America/Los_Angeles',
      ),
    ).toEqual({
      created_at__after: '2026-03-08T08:00:00Z',
      created_at__before: '2026-03-09T06:59:59.999999Z',
    })
  })
})
