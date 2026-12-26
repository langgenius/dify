import type { inferParserType } from 'nuqs/server'
import type { SortType } from './status-filter'
import { createLoader, createParser, createSerializer, parseAsString } from 'nuqs/server'
import {
  DEFAULT_DOCUMENT_LIST_KEYWORD,
  DEFAULT_DOCUMENT_LIST_LIMIT,
  DEFAULT_DOCUMENT_LIST_PAGE,
  DEFAULT_DOCUMENT_LIST_SORT,
  DEFAULT_DOCUMENT_LIST_STATUS,
  sanitizeStatusValue,
  toDocumentListQuery,
} from './status-filter'

const ALLOWED_SORT_VALUES: SortType[] = ['-created_at', 'created_at', '-hit_count', 'hit_count']

export const sanitizeSortValue = (value?: string | null): SortType => {
  if (!value) return DEFAULT_DOCUMENT_LIST_SORT

  return (
    ALLOWED_SORT_VALUES.includes(value as SortType) ? value : DEFAULT_DOCUMENT_LIST_SORT
  ) as SortType
}

export const sanitizePageValue = (value: number): number => {
  return Number.isInteger(value) && value > 0 ? value : DEFAULT_DOCUMENT_LIST_PAGE
}

export const sanitizeLimitValue = (value: number): number => {
  return Number.isInteger(value) && value > 0 && value <= 100 ? value : DEFAULT_DOCUMENT_LIST_LIMIT
}

const parseAsPage = createParser<number>({
  parse: (value) => {
    const n = Number.parseInt(value, 10)
    return Number.isNaN(n) || n <= 0 ? null : n
  },
  serialize: (value) => value.toString(),
}).withDefault(DEFAULT_DOCUMENT_LIST_PAGE)

const parseAsLimit = createParser<number>({
  parse: (value) => {
    const n = Number.parseInt(value, 10)
    return Number.isNaN(n) || n <= 0 || n > 100 ? null : n
  },
  serialize: (value) => value.toString(),
}).withDefault(DEFAULT_DOCUMENT_LIST_LIMIT)

const parseAsDocStatus = createParser<string>({
  parse: (value) => sanitizeStatusValue(value),
  serialize: (value) => value,
}).withDefault(DEFAULT_DOCUMENT_LIST_STATUS)

const parseAsDocSort = createParser<SortType>({
  parse: (value) => sanitizeSortValue(value),
  serialize: (value) => value,
}).withDefault(DEFAULT_DOCUMENT_LIST_SORT)

const parseAsKeyword = parseAsString.withDefault(DEFAULT_DOCUMENT_LIST_KEYWORD)

export const documentListParsers = {
  page: parseAsPage,
  limit: parseAsLimit,
  keyword: parseAsKeyword,
  status: parseAsDocStatus,
  sort: parseAsDocSort,
}

export type DocumentListQuery = inferParserType<typeof documentListParsers>

export const serializeDocumentListQuery = createSerializer(documentListParsers)

const loadDocumentListQuery = createLoader(documentListParsers)

/** The first request of the document list, as the page derives it from its URL. */
export const parseDocumentListRouteQuery = (searchParams: URLSearchParams) =>
  toDocumentListQuery(loadDocumentListQuery(searchParams))
