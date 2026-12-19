import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { produce } from 'immer'
import { createContext, use } from 'react'
import { createStore, useStore } from 'zustand'

type DatasetsDetailStore = {
  datasetsDetail: Record<string, DatasetDetailWithPartialMembersResponse>
  deletedDatasetIds: string[]
  updateDatasetsDetail: (datasetsDetail: DatasetDetailWithPartialMembersResponse[]) => void
  markDatasetsDeleted: (datasetIds: string[]) => void
}

export const createDatasetsDetailStore = () => {
  return createStore<DatasetsDetailStore>((set, get) => ({
    datasetsDetail: {},
    deletedDatasetIds: [],
    updateDatasetsDetail: (datasets: DatasetDetailWithPartialMembersResponse[]) => {
      const oldDatasetsDetail = get().datasetsDetail
      const datasetsDetail = datasets.reduce<
        Record<string, DatasetDetailWithPartialMembersResponse>
      >((acc, dataset) => {
        acc[dataset.id] = dataset
        return acc
      }, {})
      // Merge new datasets detail into old one
      const newDatasetsDetail = produce(oldDatasetsDetail, (draft) => {
        Object.entries(datasetsDetail).forEach(([key, value]) => {
          draft[key] = value
        })
      })
      set({ datasetsDetail: newDatasetsDetail })
    },
    markDatasetsDeleted: (datasetIds: string[]) => {
      const deletedDatasetIds = get().deletedDatasetIds
      const newIds = datasetIds.filter((id) => !deletedDatasetIds.includes(id))
      if (newIds.length) set({ deletedDatasetIds: [...deletedDatasetIds, ...newIds] })
    },
  }))
}

export const DatasetsDetailContext = createContext<
  ReturnType<typeof createDatasetsDetailStore> | undefined
>(undefined)

export const useDatasetsDetailStore = <T>(selector: (state: DatasetsDetailStore) => T): T => {
  const store = use(DatasetsDetailContext)
  if (!store) throw new Error('Missing DatasetsDetailContext.Provider in the tree')

  return useStore(store, selector)
}
