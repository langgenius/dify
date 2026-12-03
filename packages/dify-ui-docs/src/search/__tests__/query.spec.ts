import type { SearchIndex, SearchRecord } from '../types'
import { describe, expect, it } from 'vite-plus/test'
import { highlightRanges, parseSearchIndex, prepareIndex, searchIndex } from '../query'

function record(
  page: number,
  fields: Partial<SearchRecord> & Pick<SearchRecord, 'title'>,
): SearchRecord {
  return { page, kind: 'heading', anchor: '', parents: [], text: '', inherited: false, ...fields }
}

const index: SearchIndex = {
  pages: [
    {
      url: '/get-started/installation',
      title: 'Installation',
      section: 'Get started',
      description: 'Add the package.',
    },
    {
      url: '/components/dialog',
      title: 'Dialog',
      section: 'Components',
      description: 'A modal surface for a focused task.',
    },
    {
      url: '/components/alert-dialog',
      title: 'Alert Dialog',
      section: 'Components',
      description: 'Confirm a decision.',
    },
    {
      url: '/guides/overlays',
      title: 'Overlays',
      section: 'Guides',
      description: 'Layering rules.',
    },
  ],
  records: [
    record(0, { kind: 'page', title: 'Installation' }),
    record(1, { kind: 'page', title: 'Dialog' }),
    record(1, {
      title: 'Scrolling body',
      anchor: 'scrolling-body',
      parents: ['Examples'],
      text: 'The body scrolls between header and footer.',
    }),
    record(1, {
      kind: 'part',
      title: 'DialogTrigger',
      anchor: 'dialogtrigger',
      text: 'Opens the dialog.',
    }),
    record(1, {
      kind: 'prop',
      title: 'nativeButton',
      anchor: 'dialogtrigger-nativebutton',
      parents: ['DialogTrigger'],
      inherited: true,
    }),
    record(2, { kind: 'page', title: 'Alert Dialog' }),
    record(3, { kind: 'page', title: 'Overlays' }),
    record(3, { title: 'Focus', anchor: 'focus', text: 'A modal traps focus until it closes.' }),
  ],
}

const prepared = prepareIndex(index)

function titles(query: string) {
  return searchIndex(prepared, query).flatMap((group) => group.items.map((item) => item.title))
}

describe('searchIndex', () => {
  it('puts the exact component name first and groups results by page', () => {
    const groups = searchIndex(prepared, 'dialog')
    expect(groups[0]?.label).toBe('Dialog')
    expect(groups[0]?.items[0]).toMatchObject({ title: 'Dialog', url: '/components/dialog' })
    expect(groups.map((group) => group.label)).toEqual(['Dialog', 'Alert Dialog'])
  })

  it('weighs titles over headings context, descriptions and body text', () => {
    expect(titles('focus')).toEqual(['Focus', 'Dialog'])
    expect(titles('traps')).toEqual(['Focus'])
  })

  it('requires every term and lets the page title qualify a heading', () => {
    expect(titles('dialog scrolling')).toEqual(['Scrolling body'])
    expect(titles('dialog missing')).toEqual([])
  })

  it('finds camel-cased props by any word and links to their row anchor', () => {
    const [group] = searchIndex(prepared, 'button')
    expect(group?.items[0]).toMatchObject({
      title: 'nativeButton',
      url: '/components/dialog#dialogtrigger-nativebutton',
      parents: ['DialogTrigger'],
      inherited: true,
    })
  })

  it('excerpts body text around the first match', () => {
    const [group] = searchIndex(prepared, 'footer')
    expect(group?.items[0]?.excerpt).toBe('The body scrolls between header and footer.')
    const long = prepareIndex({
      pages: index.pages,
      records: [
        record(1, { title: 'Long', text: `${'Lorem ipsum dolor '.repeat(6)}needle here.` }),
      ],
    })
    expect(searchIndex(long, 'needle')[0]?.items[0]?.excerpt).toBe(
      '…ipsum dolor Lorem ipsum dolor needle here.',
    )
  })
})

describe('parseSearchIndex', () => {
  it('rejects records with an unknown kind or a page out of range', () => {
    expect(parseSearchIndex(index)).toEqual(index)
    expect(() =>
      parseSearchIndex({ ...index, records: [{ ...index.records[0], kind: 'bogus' }] }),
    ).toThrow()
    expect(() =>
      parseSearchIndex({ ...index, records: [{ ...index.records[0], page: 9 }] }),
    ).toThrow()
  })
})

describe('highlightRanges', () => {
  it('marks every occurrence of every term and merges overlaps', () => {
    expect(highlightRanges('Scrolling body', 'scroll body')).toEqual([
      [0, 6],
      [10, 14],
    ])
    expect(highlightRanges('Dialog dialog', 'dia log')).toEqual([
      [0, 6],
      [7, 13],
    ])
  })
})
