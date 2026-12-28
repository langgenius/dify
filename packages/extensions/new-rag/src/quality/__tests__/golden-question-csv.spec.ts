// @vitest-environment node

import { parseGoldenQuestionCsv } from '../golden-question-csv'
import { maxGoldenQuestionCsvRows } from '../golden-question-csv-limits'

describe('parseGoldenQuestionCsv', () => {
  // spec: knowledge-quality/choose-a-valid-file
  // spec: knowledge-quality/import-a-mixed-file
  // spec: knowledge-quality/several-tags-in-one-cell
  it('accepts localized headers and quoted tag lists', () => {
    expect(
      parseGoldenQuestionCsv('问题,证据,标签\n退款期多久?,退款期为 30 天,"billing,政策"'),
    ).toEqual([
      {
        evidence: '退款期为 30 天',
        question: '退款期多久?',
        tags: ['billing', '政策'],
      },
    ])
  })

  // spec: knowledge-quality/a-row-lacks-evidence
  // spec: knowledge-quality/the-file-is-outside-the-bounds
  it('requires exactly the question, evidence, and tags columns', () => {
    expect(() => parseGoldenQuestionCsv('question,evidence,tags,notes\nQ,E,T,N')).toThrow('headers')
    expect(() => parseGoldenQuestionCsv('question,evidence,tags\nQ,,T')).toThrow('required')
  })

  // spec: knowledge-quality/the-file-has-too-many-rows
  it('rejects imports above the batch limit before submission', () => {
    const rows = Array.from(
      { length: maxGoldenQuestionCsvRows + 1 },
      (_, index) => `Question ${index},Evidence ${index},tag`,
    )
    expect(() => parseGoldenQuestionCsv(`question,evidence,tags\n${rows.join('\n')}`)).toThrow(
      'tooManyRows',
    )
  })
})
