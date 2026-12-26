// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { parseDateValue } from '../date-value'

describe('parseDateValue', () => {
  it.each(['2024-02-29', '2000-02-29', '2023-02-28', '0099-01-01', '9999-12-31'])(
    'returns canonical valid civil dates unchanged: %s',
    (value) => {
      expect(parseDateValue(value)).toBe(value)
    },
  )

  it.each([
    '2023-02-29',
    '1900-02-29',
    '2024-04-31',
    '2025-02-30',
    '2025-00-10',
    '2025-13-01',
    '2025-01-00',
    '0000-01-01',
  ])('rejects impossible or year-zero calendar dates: %s', (value) => {
    expect(parseDateValue(value)).toBeUndefined()
  })

  it.each([
    '',
    '2025-02',
    '2025-2-03',
    '2025-02-3',
    '2025-02-03T00:00:00Z',
    ' 2025-02-03',
    '2025-02-03 ',
    '2025/02/03',
    'not-a-date',
  ])('rejects malformed date strings: %s', (value) => {
    expect(parseDateValue(value)).toBeUndefined()
  })

  it.each([
    { label: 'undefined', value: undefined },
    { label: 'null', value: null },
    { label: 'number', value: 20250203 },
    { label: 'boolean', value: true },
    { label: 'object', value: {} },
    { label: 'array', value: [] },
    { label: 'Date instance', value: new Date('2025-02-03T00:00:00Z') },
  ])('rejects non-string input ($label)', ({ value }) => {
    expect(parseDateValue(value)).toBeUndefined()
  })
})
