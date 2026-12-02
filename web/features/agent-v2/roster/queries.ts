import type { GetExternalAgentsData } from '@dify/contracts/api/console/external-agents/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { RosterFilterValue } from './components/roster-filter'
import { keepPreviousData, noop } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import {
  externalRosterQueryParsers,
  rosterCreatedByMeQueryParser,
  rosterFilterQueryParser,
  rosterKeywordQueryParser,
  rosterQueryParamNames,
  rosterSortByQueryParser,
  rosterTabQueryParsers,
  rosterTagIdsQueryParser,
} from './query-params'

const DIFY_ROSTER_PAGE_SIZE = 30
const EXTERNAL_ROSTER_PAGE_SIZE = 20

type DifyRosterSortBy = typeof rosterSortByQueryParser.defaultValue
type ExternalRosterStatus = typeof externalRosterQueryParsers.external_status.defaultValue
type ExternalRosterSortBy = typeof externalRosterQueryParsers.external_sort_by.defaultValue

export type DifyRosterQueryParams = {
  keyword: string
  tagIds: string[]
  createdByMe: boolean
  filter: RosterFilterValue
  sortBy: DifyRosterSortBy
}

export type ExternalRosterQueryParams = {
  keyword: string
  tagIds: string[]
  status: ExternalRosterStatus
  connectedByMe: boolean
  sortBy: ExternalRosterSortBy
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

export function buildDifyRosterQueryInput(
  page: number,
  { keyword, tagIds, createdByMe, filter, sortBy }: DifyRosterQueryParams,
) {
  const trimmedKeyword = keyword.trim()
  return {
    query: {
      page,
      limit: DIFY_ROSTER_PAGE_SIZE,
      sort_by: sortBy,
      ...(trimmedKeyword ? { name: trimmedKeyword } : {}),
      ...(tagIds.length ? { tag_ids: tagIds } : {}),
      ...(createdByMe ? { is_created_by_me: true } : {}),
      ...(filter !== 'all' ? { publication_status: filter } : {}),
    },
  }
}

export function difyRosterInfiniteOptions(params: DifyRosterQueryParams) {
  return consoleQuery.agent.get.infiniteOptions({
    input: (pageParam) => buildDifyRosterQueryInput(Number(pageParam), params),
    getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
    initialPageParam: 1,
    placeholderData: keepPreviousData,
  })
}

function buildExternalRosterQueryInput(
  page: number,
  { keyword, tagIds, status, connectedByMe, sortBy }: ExternalRosterQueryParams,
): Pick<GetExternalAgentsData, 'query'> {
  const trimmedKeyword = keyword.trim().slice(0, 255)
  const resolvedSortBy = sortBy === 'last_modified' ? 'updated_at' : 'created_at'
  const resolvedSortOrder = sortBy === 'earliest_created' ? 'asc' : 'desc'

  return {
    query: {
      page,
      limit: EXTERNAL_ROSTER_PAGE_SIZE,
      connected_by_me: connectedByMe,
      sort_by: resolvedSortBy,
      sort_order: resolvedSortOrder,
      ...(trimmedKeyword ? { keyword: trimmedKeyword } : {}),
      ...(tagIds.length ? { tag_ids: tagIds } : {}),
      ...(status === 'all' ? {} : { enabled: status === 'enabled' }),
    },
  }
}

export function externalRosterInfiniteOptions(params: ExternalRosterQueryParams) {
  return consoleQuery.externalAgents.get.infiniteOptions({
    input: (pageParam) => buildExternalRosterQueryInput(Number(pageParam), params),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.page * last.limit < last.total ? last.page + 1 : undefined),
    placeholderData: keepPreviousData,
  })
}

export function prefetchAgentsRouteQueries(
  queryClient: QueryClient,
  searchParams?: URLSearchParams | string,
) {
  const params = toURLSearchParams(searchParams)
  const agentType = parseSearchParam(
    params,
    rosterQueryParamNames.type,
    rosterTabQueryParsers[rosterQueryParamNames.type],
  )

  if (agentType === 'external') {
    const keyword = parseSearchParam(
      params,
      'external_keyword',
      externalRosterQueryParsers.external_keyword,
    )
    const tagIds = parseSearchParam(
      params,
      'external_tag_ids',
      externalRosterQueryParsers.external_tag_ids,
    )
    const status = parseSearchParam(
      params,
      'external_status',
      externalRosterQueryParsers.external_status,
    )
    const connectedByMe = parseSearchParam(
      params,
      'external_connected_by_me',
      externalRosterQueryParsers.external_connected_by_me,
    )
    const sortBy = parseSearchParam(
      params,
      'external_sort_by',
      externalRosterQueryParsers.external_sort_by,
    )

    return Promise.all([
      queryClient
        .query(
          consoleQuery.externalAgents.capabilities.get.queryOptions({
            meta: { errorToast: false },
          }),
        )
        .catch(noop),
      queryClient
        .infiniteQuery({
          ...externalRosterInfiniteOptions({
            keyword,
            tagIds,
            status,
            connectedByMe,
            sortBy,
          }),
          meta: { errorToast: false },
        })
        .catch(noop),
    ])
  }

  const keyword = parseSearchParam(params, rosterQueryParamNames.keyword, rosterKeywordQueryParser)
  const tagIds = parseSearchParam(params, rosterQueryParamNames.tagIds, rosterTagIdsQueryParser)
  const createdByMe = parseSearchParam(
    params,
    rosterQueryParamNames.createdByMe,
    rosterCreatedByMeQueryParser,
  )
  const filter = parseSearchParam(params, rosterQueryParamNames.filter, rosterFilterQueryParser)
  const sortBy = parseSearchParam(params, rosterQueryParamNames.sortBy, rosterSortByQueryParser)

  return queryClient
    .infiniteQuery({
      ...difyRosterInfiniteOptions({
        keyword,
        tagIds,
        createdByMe,
        filter,
        sortBy,
      }),
      meta: { errorToast: false },
    })
    .catch(noop)
}
