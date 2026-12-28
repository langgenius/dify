// @vitest-environment node

import { linkedLogRange } from '../use-linked-agent-log'

describe('linkedLogRange', () => {
  it.each([
    ['2026-11-01T05:00:00Z', '2026-11-01 01:00', '2026-11-01 01:01'],
    ['2026-11-01T06:00:00Z', '2026-11-01 01:00', '2026-11-01 01:01'],
    ['2026-11-01T06:59:59Z', '2026-11-01 01:59', '2026-11-01 02:00'],
    ['2026-11-01T04:20:00Z', '2026-11-01 00:20', '2026-11-01 00:21'],
    ['2026-03-08T06:59:59Z', '2026-03-08 01:59', '2026-03-08 03:00'],
  ])('queries the local minute containing %s', (instant, start, end) => {
    expect(linkedLogRange(Date.parse(instant) / 1000, 'America/New_York')).toEqual({ start, end })
  })

  it.each([
    ['Australia/Lord_Howe', '2026-04-04T14:45:00Z', '2026-04-05 01:45', '2026-04-05 01:46'],
    ['Antarctica/Troll', '2026-10-24T23:50:00Z', '2026-10-25 01:50', '2026-10-25 01:51'],
  ])('uses the same one-minute lookup in %s', (timezone, instant, start, end) => {
    expect(linkedLogRange(Date.parse(instant) / 1000, timezone)).toEqual({ start, end })
  })

  it('skips the optional name lookup when the end would precede the start', () => {
    expect(
      linkedLogRange(Date.parse('2026-11-01T05:59:59Z') / 1000, 'America/New_York'),
    ).toBeUndefined()
  })
})
