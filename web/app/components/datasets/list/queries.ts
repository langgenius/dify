import type { QueryClient } from '@tanstack/react-query'
import { keepPreviousData, noop } from '@tanstack/react-query'
import { parseAsStringLiteral } from 'nuqs'
import { consoleQuery } from '@/service/console'
import { creatorIdsParser } from '../creator-filter-query'

const DATASET_LIST_PAGE_SIZE = 30
const KNOWLEDGE_SPACE_PAGE_SIZE = 30
const TAG_FILTER_MAX_ID_LENGTH = 255
const TAG_FILTER_MAX_SELECTION = 100

const knowledgeViewParser = parseAsStringLiteral(['classic', 'agent']).withDefault('classic')

export type DatasetListQuery = {
  creatorIds: string[]
  includeAll: boolean
  keyword: string
  tagIds: string[]
}

export type KnowledgeSpacesListQuery = {
  creatorIds: string[]
  query: string
  tagIds: string[]
}

function toURLSearchParams(searchParams?: URLSearchParams | string) {
  return searchParams instanceof URLSearchParams ? searchParams : new URLSearchParams(searchParams)
}

function parseSearchParam<T>(
  params: URLSearchParams,
  key: string,
  parser: { parse: (value: string) => T | null; readonly defaultValue: NonNullable<T> },
): NonNullable<T> {
  const raw = params.get(key)
  if (raw === null) return parser.defaultValue
  return parser.parse(raw) ?? parser.defaultValue
}

function normalizeTagIds(tagIds: string[]) {
  return [...new Set(tagIds)]
    .filter((tagId) => tagId.length > 0 && tagId.length <= TAG_FILTER_MAX_ID_LENGTH)
    .slice(0, TAG_FILTER_MAX_SELECTION)
}

export function datasetListInfiniteOptions({
  creatorIds,
  includeAll,
  keyword,
  tagIds,
}: DatasetListQuery) {
  return consoleQuery.datasets.get.infiniteOptions({
    input: (pageParam) => ({
      query: {
        page: Number(pageParam),
        limit: DATASET_LIST_PAGE_SIZE,
        include_all: includeAll,
        ...(tagIds.length > 0 ? { tag_ids: tagIds } : {}),
        ...(creatorIds.length > 0 ? { creator_ids: creatorIds } : {}),
        ...(keyword ? { keyword } : {}),
      },
    }),
    getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
    initialPageParam: 1,
    placeholderData: keepPreviousData,
  })
}

export function knowledgeSpacesListInfiniteOptions({
  creatorIds,
  query,
  tagIds,
}: KnowledgeSpacesListQuery) {
  const trimmedQuery = query.trim()
  return consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
    input: (pageParam) => ({
      query: {
        limit: KNOWLEDGE_SPACE_PAGE_SIZE,
        page: Number(pageParam),
        ...(creatorIds.length > 0 ? { creator_ids: creatorIds } : {}),
        ...(tagIds.length > 0 ? { tag_ids: tagIds } : {}),
        ...(trimmedQuery ? { query: trimmedQuery } : {}),
      },
    }),
    getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
    initialPageParam: 1,
  })
}

export function prefetchDatasetsRouteQueries(
  queryClient: QueryClient,
  options?: {
    searchParams?: URLSearchParams | string
    enableKnowledgeFs?: boolean
  },
) {
  const params = toURLSearchParams(options?.searchParams)
  const view = parseSearchParam(params, 'view', knowledgeViewParser)
  const creatorIds = parseSearchParam(params, 'creator_ids', creatorIdsParser)

  if (options?.enableKnowledgeFs && view === 'agent') {
    const query = params.get('query')?.trim() ?? ''
    const rawTagIds = params.get('tag_ids')
    const tagIds = rawTagIds === null ? [] : normalizeTagIds(rawTagIds.split(';'))

    return queryClient
      .infiniteQuery({
        ...knowledgeSpacesListInfiniteOptions({
          creatorIds,
          query,
          tagIds,
        }),
        meta: { errorToast: false },
      })
      .catch(noop)
  }

  return queryClient
    .infiniteQuery({
      ...datasetListInfiniteOptions({
        creatorIds,
        includeAll: false,
        keyword: '',
        tagIds: [],
      }),
      meta: { errorToast: false },
    })
    .catch(noop)
}
