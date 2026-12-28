import { DisplayStatusList } from '@/models/datasets'

export type SortType = 'created_at' | 'hit_count' | '-created_at' | '-hit_count'

export const DEFAULT_DOCUMENT_LIST_PAGE = 1
export const DEFAULT_DOCUMENT_LIST_LIMIT = 10
export const DEFAULT_DOCUMENT_LIST_KEYWORD = ''
export const DEFAULT_DOCUMENT_LIST_STATUS = 'all'
export const DEFAULT_DOCUMENT_LIST_SORT: SortType = '-created_at'

const KNOWN_STATUS_VALUES = new Set<string>([
  'all',
  ...DisplayStatusList.map((item) => item.toLowerCase()),
])

const URL_STATUS_ALIASES: Record<string, string> = {
  active: 'available',
}

const QUERY_STATUS_ALIASES: Record<string, string> = {
  enabled: 'available',
}

export const sanitizeStatusValue = (value?: string | null) => {
  if (!value) return 'all'

  const normalized = value.toLowerCase()
  if (URL_STATUS_ALIASES[normalized]) return URL_STATUS_ALIASES[normalized]

  return KNOWN_STATUS_VALUES.has(normalized) ? normalized : 'all'
}

export const normalizeStatusForQuery = (value?: string | null) => {
  const sanitized = sanitizeStatusValue(value)
  if (sanitized === 'all') return 'all'

  return QUERY_STATUS_ALIASES[sanitized] || sanitized
}

export const toDocumentListQuery = ({
  status,
  sort,
  ...query
}: {
  keyword: string
  page: number
  limit: number
  sort?: string
  status?: string
}) => {
  const normalizedStatus = normalizeStatusForQuery(status)
  return {
    ...query,
    ...(sort && { sort }),
    ...(normalizedStatus && normalizedStatus !== 'all' && { status: normalizedStatus }),
  }
}

export const getDefaultDocumentListQuery = () =>
  toDocumentListQuery({
    page: DEFAULT_DOCUMENT_LIST_PAGE,
    limit: DEFAULT_DOCUMENT_LIST_LIMIT,
    keyword: DEFAULT_DOCUMENT_LIST_KEYWORD,
    status: DEFAULT_DOCUMENT_LIST_STATUS,
    sort: DEFAULT_DOCUMENT_LIST_SORT,
  })
