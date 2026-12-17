import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { QueryObserverResult, RefetchOptions } from '@tanstack/react-query'
import type { IndexingType } from '@/models/datasets'
import { createContext, useContextSelector } from 'use-context-selector'

type DatasetDetailContextValue = {
  indexingTechnique?: IndexingType
  dataset?: DatasetDetailWithPartialMembersResponse
  mutateDatasetRes?: (
    options?: RefetchOptions,
  ) => Promise<QueryObserverResult<DatasetDetailWithPartialMembersResponse, Error>>
}
const DatasetDetailContext = createContext<DatasetDetailContextValue>({})

export const useDatasetDetailContext = () => useContextSelector(DatasetDetailContext, (v) => v)

export const useDatasetDetailContextWithSelector = <T>(
  selector: (value: DatasetDetailContextValue) => T,
): T => {
  return useContextSelector(DatasetDetailContext, selector)
}
export default DatasetDetailContext
