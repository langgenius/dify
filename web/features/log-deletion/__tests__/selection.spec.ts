import type { DeletionSelection } from '../selection'
import { deletionFilters } from '../selection'

const selection: DeletionSelection = {
  period: 'custom',
  identities: [],
  annotation: 'all',
  status: 'all',
}

// spec: app-log-deletion/select-a-bounded-deletion-period
it.each([
  ['2026-03-08', '2026-03-08T08:00:00.000Z', '2026-03-09T06:59:59.999999Z'],
  ['2026-11-01', '2026-11-01T07:00:00.000Z', '2026-11-02T07:59:59.999999Z'],
])('includes the full local day on the daylight saving transition %s', (date, start, end) => {
  const customRange = { start: date, end: date }
  expect(
    deletionFilters('conversation', { ...selection, customRange }, 'America/Los_Angeles'),
  ).toMatchObject({ start, end })
})

// spec: app-log-deletion/select-a-bounded-deletion-period
it.each(['', '9', 'allTime', 'custom'])('rejects an unbounded selection (%s)', (period) => {
  expect(deletionFilters('conversation', { ...selection, period }, 'UTC')).toBeNull()
})

// spec: app-log-deletion/reject-an-ambiguous-scope
it('rejects a custom range that ends before it starts', () => {
  const customRange = { start: '2026-11-18', end: '2026-11-17' }
  expect(deletionFilters('workflow', { ...selection, customRange }, 'Asia/Shanghai')).toBeNull()
})

// spec: app-log-deletion/select-a-bounded-deletion-period
it.each([
  ['last7days', '2026-11-11T20:15:00.000Z'],
  ['last30days', '2026-10-19T20:15:00.000Z'],
])('includes the entire current minute for the Agent preset %s', (period, start) => {
  vi.useFakeTimers({ toFake: ['Date'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  vi.setSystemTime(new Date('2026-11-18T20:15:47Z'))
  expect(deletionFilters('agent', { ...selection, period }, 'Asia/Shanghai')).toMatchObject({
    start,
    end: '2026-11-18T20:15:59.999999Z',
  })
})

it('keeps the current Agent minute when the clock moves back', () => {
  vi.useFakeTimers({ toFake: ['Date'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  vi.setSystemTime(new Date('2026-11-01T09:31:04Z'))
  expect(
    deletionFilters('agent', { ...selection, period: 'last7days' }, 'America/Los_Angeles'),
  ).toMatchObject({
    start: '2026-10-25T08:31:00.000Z',
    end: '2026-11-01T09:31:59.999999Z',
  })
})
