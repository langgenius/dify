import type { KnowledgeRetrievalNodeType } from '../nodes/knowledge-retrieval/types'
import type { CommonNodeType, Node } from '../types'
import { useCallback, useEffect, useEffectEvent, useState } from 'react'
import { reportRequestError } from '@/app/query-error-toast'
import { BlockEnum } from '../types'
import { lookupDatasets } from './lookup'
import { createDatasetsDetailStore, DatasetsDetailContext } from './store'

type DatasetsDetailProviderProps = {
  nodes: Node[]
  children: React.ReactNode
}

const DatasetsDetailProvider = ({ nodes, children }: DatasetsDetailProviderProps) => {
  const [store] = useState(createDatasetsDetailStore)

  const updateDatasetsDetail = useCallback(
    async (datasetIds: string[]) => {
      const { datasets, deletedDatasetIds } = await lookupDatasets(datasetIds)
      if (datasets.length > 0) store.getState().updateDatasetsDetail(datasets)
      store.getState().markDatasetsDeleted(deletedDatasetIds)
    },
    [store],
  )

  const allDatasetIds = nodes
    .filter((node) => node.data.type === BlockEnum.KnowledgeRetrieval)
    .reduce<string[]>((acc, node) => {
      return Array.from(
        new Set([...acc, ...(node.data as CommonNodeType<KnowledgeRetrievalNodeType>).dataset_ids]),
      )
    }, [])
  const datasetIdsKey = JSON.stringify(allDatasetIds)

  const syncDatasetsDetail = useEffectEvent(() => {
    if (allDatasetIds.length === 0) return
    updateDatasetsDetail(allDatasetIds).catch((error) => reportRequestError(error))
  })

  useEffect(() => {
    syncDatasetsDetail()
  }, [datasetIdsKey])

  return <DatasetsDetailContext value={store}>{children}</DatasetsDetailContext>
}

export default DatasetsDetailProvider
