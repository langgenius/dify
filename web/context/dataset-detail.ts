import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { QueryObserverResult, RefetchOptions } from '@tanstack/react-query'
import type { IndexingType } from '@/models/datasets'
import { createContext, use } from 'react'

type DatasetDetailContextValue = {
  indexingTechnique?: IndexingType
  dataset?: DatasetDetailWithPartialMembersResponse
  mutateDatasetRes?: (
    options?: RefetchOptions,
  ) => Promise<QueryObserverResult<DatasetDetailWithPartialMembersResponse, Error>>
}
const DatasetDetailContext = createContext<DatasetDetailContextValue>({})

export const useDatasetDetailContext = () => use(DatasetDetailContext)

export const useDatasetDetailContextWithSelector = <T>(
  selector: (value: DatasetDetailContextValue) => T,
): T => {
  return selector(use(DatasetDetailContext))
}
export default DatasetDetailContext
