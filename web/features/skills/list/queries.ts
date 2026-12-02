import type { QueryClient } from '@tanstack/react-query'
import { noop } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { skillKeywordQueryParser, skillQueryParamNames, skillTagQueryParser } from './query-params'

const SKILLS_PAGE_SIZE = 20

export type SkillsListQuery = {
  keyword: string
  selectedTags: string[]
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

export function skillsListInfiniteOptions({ keyword, selectedTags }: SkillsListQuery) {
  const trimmedKeyword = keyword.trim()
  return consoleQuery.workspaces.current.skills.get.infiniteOptions({
    input: (pageParam) => ({
      query: {
        limit: SKILLS_PAGE_SIZE,
        page: Number(pageParam),
        ...(trimmedKeyword ? { keyword: trimmedKeyword } : {}),
        ...(selectedTags.length > 0 ? { tag: selectedTags } : {}),
      },
    }),
    getNextPageParam: (lastPage) => (lastPage.has_more ? (lastPage.page ?? 1) + 1 : undefined),
    initialPageParam: 1,
  })
}

export function prefetchSkillsRouteQueries(
  queryClient: QueryClient,
  searchParams?: URLSearchParams | string,
) {
  const params = toURLSearchParams(searchParams)
  const keyword = parseSearchParam(params, skillQueryParamNames.keyword, skillKeywordQueryParser)
  const selectedTags = parseSearchParam(params, skillQueryParamNames.tag, skillTagQueryParser)

  return queryClient
    .infiniteQuery({
      ...skillsListInfiniteOptions({
        keyword,
        selectedTags,
      }),
      meta: { errorToast: false },
    })
    .catch(noop)
}
