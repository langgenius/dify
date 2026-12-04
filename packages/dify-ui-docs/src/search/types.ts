type SearchRecordKind = 'page' | 'heading' | 'text'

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

export type { SearchRecordKind, SearchResult, SearchResultGroup }
