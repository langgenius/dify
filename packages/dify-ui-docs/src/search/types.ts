type SearchRecordKind = 'page' | 'heading' | 'text'

type SearchResult = {
  id: string
  url: string
  kind: SearchRecordKind
  title: string
  excerpt: string
}

type SearchResultGroup = {
  id: string
  label: string
  meta: string
  items: SearchResult[]
}

export type { SearchRecordKind, SearchResult, SearchResultGroup }
