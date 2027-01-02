// @vitest-environment node

import { linkedLogRange } from '../use-linked-agent-log'

describe('linkedLogRange', () => {
  it.each([
    ['2026-11-01T05:00:00Z', '2026-11-01 00:59', '2026-11-01 01:00'],
    ['2026-11-01T05:59:59Z', '2026-11-01 00:59', '2026-11-01 01:00'],
    ['2026-11-01T06:00:00Z', '2026-11-01 01:00', '2026-11-01 01:01'],
    ['2026-11-01T06:59:59Z', '2026-11-01 01:59', '2026-11-01 02:00'],
    ['2026-11-01T04:20:00Z', '2026-11-01 00:20', '2026-11-01 00:21'],
    ['2026-03-08T06:59:59Z', '2026-03-08 01:59', '2026-03-08 03:00'],
  ])('includes %s in the narrowest local bounds accepted by Agent logs', (instant, start, end) => {
    expect(linkedLogRange(Date.parse(instant) / 1000, 'America/New_York')).toEqual({ start, end })
  })

  it.each([
    ['Australia/Lord_Howe', '2026-04-04T14:45:00Z', '2026-04-05 01:29', '2026-04-05 01:30'],
    ['Antarctica/Troll', '2026-10-24T23:50:00Z', '2026-10-25 00:59', '2026-10-25 01:00'],
  ])('uses the actual rollback for %s', (timezone, instant, start, end) => {
    expect(linkedLogRange(Date.parse(instant) / 1000, timezone)).toEqual({ start, end })
  })
})
