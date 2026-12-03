import type {
  SearchIndex,
  SearchPage,
  SearchRecord,
  SearchRecordKind,
  SearchResult,
  SearchResultGroup,
} from './types'

type PreparedRecord = {
  record: SearchRecord
  page: SearchPage
  title: string
  titleWords: string[]
  context: string
  text: string
}

type PreparedIndex = {
  records: PreparedRecord[]
}

const kindBonus: Record<SearchRecordKind, number> = { page: 10, part: 6, heading: 3, prop: 0 }
const maxGroups = 8
const maxItemsPerGroup = 4
const excerptLead = 32
const excerptVisible = 64
const excerptLength = 180

let indexPromise: Promise<PreparedIndex> | undefined

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string')
}

function isSearchPage(value: unknown): value is SearchPage {
  return (
    isRecord(value) &&
    typeof value.url === 'string' &&
    typeof value.title === 'string' &&
    typeof value.section === 'string' &&
    typeof value.description === 'string'
  )
}

const recordKinds: ReadonlySet<unknown> = new Set<SearchRecordKind>([
  'page',
  'heading',
  'part',
  'prop',
])

function isSearchRecord(value: unknown, pageCount: number): value is SearchRecord {
  return (
    isRecord(value) &&
    Number.isInteger(value.page) &&
    (value.page as number) >= 0 &&
    (value.page as number) < pageCount &&
    recordKinds.has(value.kind) &&
    typeof value.title === 'string' &&
    typeof value.anchor === 'string' &&
    isStringArray(value.parents) &&
    typeof value.text === 'string' &&
    typeof value.inherited === 'boolean'
  )
}

function parseSearchIndex(value: unknown): SearchIndex {
  if (
    !isRecord(value) ||
    !Array.isArray(value.pages) ||
    !value.pages.every(isSearchPage) ||
    !Array.isArray(value.records)
  )
    throw new Error('Search index has an unexpected shape')
  const pages = value.pages
  if (!value.records.every((record) => isSearchRecord(record, pages.length)))
    throw new Error('Search index has an unexpected shape')
  return { pages, records: value.records }
}

function splitWords(text: string) {
  return text
    .replace(/([a-z\d])([A-Z])/g, '$1 $2')
    .toLowerCase()
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean)
}

function prepareIndex(index: SearchIndex): PreparedIndex {
  return {
    records: index.records.flatMap((record) => {
      const page = index.pages[record.page]
      if (!page) return []
      const text = record.kind === 'page' ? `${page.description} ${record.text}` : record.text
      return {
        record,
        page,
        title: record.title.toLowerCase(),
        titleWords: [...splitWords(record.title), record.title.toLowerCase()],
        context: [...record.parents, page.title].join(' ').toLowerCase(),
        text: text.toLowerCase(),
      }
    }),
  }
}

function loadSearchIndex() {
  indexPromise ??= fetch('/search-index.json')
    .then((response) => {
      if (!response.ok) throw new Error(`Search index responded ${response.status}`)
      return response.json()
    })
    .then((value: unknown) => prepareIndex(parseSearchIndex(value)))
  indexPromise.catch(() => {
    indexPromise = undefined
  })
  return indexPromise
}

function tokenize(query: string) {
  return query.toLowerCase().split(/\s+/).filter(Boolean)
}

function wordStartIndex(text: string, term: string) {
  let index = text.indexOf(term)
  while (index > 0 && /[\p{L}\p{N}]/u.test(text.charAt(index - 1)))
    index = text.indexOf(term, index + 1)
  return index
}

function scoreTerm(entry: PreparedRecord, term: string, single: boolean) {
  const { title } = entry
  if (single && title === term) return 100
  if (title.startsWith(term)) return 75
  if (entry.titleWords.some((word) => word.startsWith(term))) return 60
  if (title.includes(term)) return 35
  if (wordStartIndex(entry.context, term) !== -1) return 22
  if (entry.context.includes(term)) return 14
  if (wordStartIndex(entry.text, term) !== -1) return 12
  if (entry.text.includes(term)) return 6
  return 0
}

function scoreRecord(entry: PreparedRecord, query: string, terms: string[]) {
  let total = 0
  for (const term of terms) {
    const score = scoreTerm(entry, term, terms.length === 1)
    if (score === 0) return 0
    total += score
  }
  let score = total / terms.length + kindBonus[entry.record.kind]
  if (terms.length > 1 && entry.title === query) score += 100
  else if (terms.length > 1 && entry.title.includes(query)) score += 30
  if (entry.record.inherited) score -= 8
  return score
}

function excerpt(text: string, terms: string[]) {
  if (text === '') return ''
  const lower = text.toLowerCase()
  const hits = terms
    .map((term) => {
      const start = wordStartIndex(lower, term)
      return start === -1 ? lower.indexOf(term) : start
    })
    .filter((index) => index !== -1)
  const first = hits.length === 0 ? 0 : Math.min(...hits)
  if (first <= excerptVisible) return text.slice(0, excerptLength)
  const space = text.indexOf(' ', first - excerptLead)
  const start = space === -1 || space >= first ? first : space + 1
  return `…${text.slice(start, start + excerptLength)}`
}

function toResult(entry: PreparedRecord, terms: string[]): SearchResult {
  const { record, page } = entry
  const url = record.anchor === '' ? page.url : `${page.url}#${record.anchor}`
  const text = record.kind === 'page' ? page.description || record.text : record.text
  return {
    id: url,
    url,
    kind: record.kind,
    title: record.title,
    parents: record.parents,
    excerpt: excerpt(text, terms),
    inherited: record.inherited,
  }
}

function searchIndex(index: PreparedIndex, query: string): SearchResultGroup[] {
  const terms = tokenize(query)
  if (terms.length === 0) return []
  const normalized = terms.join(' ')
  const scored = index.records
    .map((entry, order) => ({ entry, order, score: scoreRecord(entry, normalized, terms) }))
    .filter((result) => result.score > 0)
    .sort((a, b) => b.score - a.score || a.order - b.order)
  const groups = new Map<SearchPage, SearchResultGroup>()
  for (const { entry } of scored) {
    let group = groups.get(entry.page)
    if (!group) {
      if (groups.size >= maxGroups) continue
      group = { id: entry.page.url, label: entry.page.title, meta: entry.page.section, items: [] }
      groups.set(entry.page, group)
    }
    if (group.items.length < maxItemsPerGroup) group.items.push(toResult(entry, terms))
  }
  return Array.from(groups.values())
}

function highlightRanges(text: string, query: string) {
  const lower = text.toLowerCase()
  const ranges: Array<[number, number]> = []
  for (const term of tokenize(query)) {
    let index = lower.indexOf(term)
    while (index !== -1) {
      ranges.push([index, index + term.length])
      index = lower.indexOf(term, index + term.length)
    }
  }
  ranges.sort((a, b) => a[0] - b[0])
  const merged: Array<[number, number]> = []
  for (const range of ranges) {
    const last = merged.at(-1)
    if (last && range[0] <= last[1]) last[1] = Math.max(last[1], range[1])
    else merged.push(range)
  }
  return merged
}

export { highlightRanges, loadSearchIndex, parseSearchIndex, prepareIndex, searchIndex }
export type { PreparedIndex }
