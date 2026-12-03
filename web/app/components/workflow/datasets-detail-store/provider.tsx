import type { FC } from 'react'
import type { KnowledgeRetrievalNodeType } from '../nodes/knowledge-retrieval/types'
import type { CommonNodeType, Node } from '../types'
import { useCallback, useEffect, useEffectEvent, useState } from 'react'
import { reportRequestError } from '@/app/query-error-toast'
import { fetchDatasets } from '@/service/datasets'
import { BlockEnum } from '../types'
import { createDatasetsDetailStore, DatasetsDetailContext } from './store'

type DatasetsDetailProviderProps = {
  nodes: Node[]
  children: React.ReactNode
}

const DatasetsDetailProvider: FC<DatasetsDetailProviderProps> = ({ nodes, children }) => {
  const [store] = useState(createDatasetsDetailStore)

  const updateDatasetsDetail = useCallback(
    async (datasetIds: string[]) => {
      const { data: datasetsDetail } = await fetchDatasets({
        params: { page: 1, ids: datasetIds },
      })
      if (datasetsDetail && datasetsDetail.length > 0)
        store.getState().updateDatasetsDetail(datasetsDetail)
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

  return <DatasetsDetailContext.Provider value={store}>{children}</DatasetsDetailContext.Provider>
}

export default DatasetsDetailProvider
