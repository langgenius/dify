import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { QueryObserverResult, RefetchOptions } from '@tanstack/react-query'
import { createContext, use } from 'react'

type DatasetDetailContextValue = {
  dataset?: DatasetDetailWithPartialMembersResponse
  mutateDatasetRes?: (
    options?: RefetchOptions,
  ) => Promise<QueryObserverResult<DatasetDetailWithPartialMembersResponse, Error>>
}
const DatasetDetailContext = createContext<DatasetDetailContextValue>({})

export const useDatasetDetailContext = () => use(DatasetDetailContext)

export default DatasetDetailContext
