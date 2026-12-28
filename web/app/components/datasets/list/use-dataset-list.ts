import type { DatasetListQuery } from './queries'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { datasetListInfiniteOptions } from './queries'

export const useDatasetList = (query: DatasetListQuery) => {
  return useInfiniteQuery(datasetListInfiniteOptions(query))
}

export const useInvalidDatasetList = () => {
  const queryClient = useQueryClient()

  return useCallback(() => {
    void invalidateQueryKeys(queryClient, [consoleQuery.datasets.get.key()])
  }, [queryClient])
}
