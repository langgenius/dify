type SearchRecordKind = 'page' | 'heading' | 'part' | 'prop'

type SearchPage = {
  url: string
  title: string
  section: string
  description: string
}

type SearchRecord = {
  page: number
  kind: SearchRecordKind
  title: string
  anchor: string
  parents: string[]
  text: string
  inherited: boolean
}

type SearchIndex = {
  pages: SearchPage[]
  records: SearchRecord[]
}

type SearchResult = {
  id: string
  url: string
  kind: SearchRecordKind
  title: string
  parents: string[]
  excerpt: string
  inherited: boolean
}

type SearchResultGroup = {
  id: string
  label: string
  meta: string
  items: SearchResult[]
}

export type {
  SearchIndex,
  SearchPage,
  SearchRecord,
  SearchRecordKind,
  SearchResult,
  SearchResultGroup,
}
