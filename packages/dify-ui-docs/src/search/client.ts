import type { SearchResultItem, SearchResultRecord } from 'fumadocs-core/search/client'
import type { ElementContent, Root } from 'hast'
import type { SearchResult, SearchResultGroup } from './types'
import { staticClient, useStaticSearch } from 'fumadocs-core/search/client/orama-static'
import * as React from 'react'

const searchEndpoint = '/search-index.json'
const maxGroups = 10
const maxItemsPerGroup = 4
const snippetMaxLength = 120
const snippetLeadChars = 28

/**
 * Official Fumadocs / ZBSearch BM25 parameters tuned for short documentation
 * records (titles, headings, descriptions, and section prose).
 */
const searchQueryOptions = {
  relevance: {
    k: 0.5,
    b: 0.5,
    d: 0.5,
  },
} as const

const defaultClient = staticClient({ from: searchEndpoint, search: searchQueryOptions })

function prefetchSearchIndex() {
  void Promise.resolve(defaultClient.search('')).catch(() => {})
}

function collectHastText(nodes: readonly ElementContent[]): string {
  let out = ''
  for (const node of nodes) {
    if (node.type === 'text') out += node.value
    else if (node.type === 'element') out += collectHastText(node.children)
  }
  return out
}

function plainText(record: SearchResultRecord) {
  const root: Root | undefined = record.hastContent
  const text = root
    ? collectHastText(
        root.children.filter((node): node is ElementContent => node.type !== 'doctype'),
      )
    : record.content
  return text.replace(/\s+/g, ' ').trim()
}

function snippetAroundQuery(text: string, query: string) {
  const normalizedQuery = query.trim().toLowerCase()
  if (normalizedQuery === '' || text.length <= snippetMaxLength) return text
  const lower = text.toLowerCase()
  let matchIndex = lower.indexOf(normalizedQuery)
  if (matchIndex === -1) {
    const terms = normalizedQuery.split(/\s+/).filter((term) => term.length >= 2)
    for (const term of terms) {
      const index = lower.indexOf(term)
      if (index !== -1 && (matchIndex === -1 || index < matchIndex)) matchIndex = index
    }
  }
  if (matchIndex <= 48) return text
  let start = Math.max(0, matchIndex - snippetLeadChars)
  if (start > 0) {
    const boundary = text.indexOf(' ', start)
    if (boundary !== -1 && boundary < matchIndex) start = boundary + 1
  }
  return `…${text.slice(start)}`
}

function toResultItem(record: SearchResultRecord, query: string): SearchResult {
  const kind = record.type === 'page' || record.type === 'heading' ? record.type : 'text'
  const text = plainText(record)
  return {
    id: record.id,
    url: record.url,
    kind,
    title: kind === 'text' ? snippetAroundQuery(text, query) : text,
    parents: [],
    excerpt: '',
    inherited: false,
  }
}

function groupSearchResults(items: SearchResultItem[], query: string): SearchResultGroup[] {
  const groups: SearchResultGroup[] = []
  let current: SearchResultGroup | undefined

  const pushRecord = (record: SearchResultRecord) => {
    if (record.type === 'page') {
      if (groups.length >= maxGroups) {
        current = undefined
        return
      }
      current = {
        id: record.url,
        label: plainText(record),
        meta: record.breadcrumbs?.at(-1) ?? '',
        items: [toResultItem(record, query)],
      }
      groups.push(current)
      return
    }
    if (!current) return
    const pageItem = current.items[0]
    if (
      record.type === 'text' &&
      pageItem &&
      record.url === pageItem.url &&
      pageItem.excerpt === ''
    ) {
      pageItem.excerpt = plainText(record)
      return
    }
    if (current.items.length >= maxItemsPerGroup) return
    current.items.push(toResultItem(record, query))
  }

  for (const item of items) {
    if (item.type === 'table') {
      for (const row of item.rows) pushRecord(row)
    } else {
      pushRecord(item)
    }
  }

  return groups
}

function useStaticDocsSearch() {
  const [query, setQuery] = React.useState('')
  const [attempt, setAttempt] = React.useState(0)
  const [slowForQuery, setSlowForQuery] = React.useState('')
  const trimmed = query.trim()
  const from = attempt === 0 ? searchEndpoint : `${searchEndpoint}?retry=${attempt}`
  const { onSearchChange, isLoading, data, error } = useStaticSearch({
    from,
    delayMs: 0,
    search: searchQueryOptions,
  })

  const changeQuery = (value: string) => {
    setQuery(value)
    onSearchChange(value.trim())
  }

  React.useEffect(() => {
    if (trimmed === '' || !isLoading) return
    const timer = setTimeout(() => setSlowForQuery(trimmed), 150)
    return () => clearTimeout(timer)
  }, [trimmed, isLoading])

  const slow = trimmed !== '' && isLoading && slowForQuery === trimmed
  const results = React.useMemo(
    () =>
      trimmed !== '' && data && data.query === trimmed
        ? groupSearchResults(data.items, trimmed)
        : null,
    [trimmed, data],
  )
  const isError = trimmed !== '' && error !== undefined && !isLoading
  const noResults = !isError && results !== null && results.length === 0
  const count = results?.reduce((total, group) => total + group.items.length, 0) ?? 0

  let status = ''
  if (trimmed !== '') {
    if (isLoading) status = slow ? 'Loading search…' : ''
    else if (isError) status = 'Search is unavailable.'
    else if (results !== null)
      status = noResults
        ? `No results for “${trimmed}”`
        : `${count} ${count === 1 ? 'result' : 'results'}`
  }

  const retry = () => {
    setSlowForQuery('')
    setAttempt((value) => value + 1)
  }

  return {
    query,
    setQuery: changeQuery,
    trimmed,
    hasQuery: trimmed !== '',
    results,
    noResults,
    isLoadingSlow: slow,
    isError,
    status,
    retry,
  }
}

export { groupSearchResults, prefetchSearchIndex, searchQueryOptions, useStaticDocsSearch }
