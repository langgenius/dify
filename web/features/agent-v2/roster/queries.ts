import type { RosterFilterValue } from './components/roster-filter'
import type { PrefetchQuery } from '@/service/prefetch-query'
import { consoleQuery } from '@/service/console'
import { isAgentV2Enabled } from '../feature-flag'
import {
  rosterCreatedByMeQueryParser,
  rosterFilterQueryParser,
  rosterKeywordQueryParser,
  rosterQueryParamNames,
  rosterSortByQueryParser,
  rosterTabQueryParsers,
  rosterTagIdsQueryParser,
} from './query-params'

const DIFY_ROSTER_PAGE_SIZE = 30

type DifyRosterSortBy = typeof rosterSortByQueryParser.defaultValue

export type DifyRosterQueryParams = {
  keyword: string
  tagIds: string[]
  createdByMe: boolean
  filter: RosterFilterValue
  sortBy: DifyRosterSortBy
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

/** The external tab has a list of its own. */
export const isExternalRosterUrl = (searchParams: URLSearchParams) =>
  parseSearchParam(
    searchParams,
    rosterQueryParamNames.type,
    rosterTabQueryParsers[rosterQueryParamNames.type],
  ) === 'external'

export function parseDifyRosterUrlQuery(
  searchParams?: URLSearchParams | string,
): DifyRosterQueryParams {
  const params = toURLSearchParams(searchParams)
  return {
    keyword: parseSearchParam(params, rosterQueryParamNames.keyword, rosterKeywordQueryParser),
    tagIds: parseSearchParam(params, rosterQueryParamNames.tagIds, rosterTagIdsQueryParser),
    createdByMe: parseSearchParam(
      params,
      rosterQueryParamNames.createdByMe,
      rosterCreatedByMeQueryParser,
    ),
    filter: parseSearchParam(params, rosterQueryParamNames.filter, rosterFilterQueryParser),
    sortBy: parseSearchParam(params, rosterQueryParamNames.sortBy, rosterSortByQueryParser),
  }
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
  })
}

/** What the page shows first, for its route loader and for links to it. */
export function getRosterRouteQueries(searchParams: URLSearchParams): PrefetchQuery[] {
  const tab = parseSearchParam(
    searchParams,
    rosterQueryParamNames.type,
    rosterTabQueryParsers.agent_type,
  )
  if (!isAgentV2Enabled() || tab !== 'dify') return []
  return [difyRosterInfiniteOptions(parseDifyRosterUrlQuery(searchParams))]
}
