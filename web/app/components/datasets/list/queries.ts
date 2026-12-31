import type { DatasetAvailabilityFilter } from './availability'
import { keepPreviousData } from '@tanstack/react-query'
import { parseAsStringLiteral } from 'nuqs'
import { consoleQuery } from '@/service/console'
import { creatorIdsParser } from '../creator-filter-query'

const DATASET_LIST_PAGE_SIZE = 30

export const knowledgeViewParser = parseAsStringLiteral(['classic', 'agent']).withDefault('classic')

export type DatasetListQuery = {
  availability?: DatasetAvailabilityFilter
  creatorIds: string[]
  includeAll: boolean
  keyword: string
  tagIds: string[]
}

function toURLSearchParams(searchParams?: URLSearchParams | string) {
  return searchParams instanceof URLSearchParams ? searchParams : new URLSearchParams(searchParams)
}

export function parseDatasetsRouteQuery(searchParams?: URLSearchParams | string): DatasetListQuery {
  const params = toURLSearchParams(searchParams)
  const rawCreatorIds = params.get('creator_ids')
  const creatorIds =
    rawCreatorIds === null
      ? creatorIdsParser.defaultValue
      : (creatorIdsParser.parse(rawCreatorIds) ?? creatorIdsParser.defaultValue)

  return {
    creatorIds,
    includeAll: false,
    keyword: '',
    tagIds: [],
  }
}

export function datasetListInfiniteOptions({
  availability = 'all',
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
        ...(availability !== 'all' ? { availability } : {}),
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
