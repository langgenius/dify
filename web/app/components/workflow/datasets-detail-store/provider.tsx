import type { KnowledgeRetrievalNodeType } from '../nodes/knowledge-retrieval/types'
import type { CommonNodeType, Node } from '../types'
import { useEffect, useState } from 'react'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleClient } from '@/service/console'
import { BlockEnum } from '../types'
import { createDatasetsDetailStore, DatasetsDetailContext } from './store'

type DatasetsDetailProviderProps = {
  nodes: Node[]
  children: React.ReactNode
}

const DatasetsDetailProvider = ({ nodes, children }: DatasetsDetailProviderProps) => {
  const [store] = useState(createDatasetsDetailStore)

  const allDatasetIds = nodes
    .filter((node) => node.data.type === BlockEnum.KnowledgeRetrieval)
    .reduce<string[]>((acc, node) => {
      return Array.from(
        new Set([...acc, ...(node.data as CommonNodeType<KnowledgeRetrievalNodeType>).dataset_ids]),
      )
    }, [])
  const datasetIdsKey = JSON.stringify(allDatasetIds)

  useEffect(() => {
    const datasetIds = JSON.parse(datasetIdsKey) as string[]
    if (datasetIds.length === 0) return

    const updateDatasetsDetail = async () => {
      const { data: datasetsDetail } = await consoleClient.datasets.get({
        query: { page: 1, ids: datasetIds },
      })
      if (datasetsDetail && datasetsDetail.length > 0)
        store.getState().updateDatasetsDetail(datasetsDetail)
    }
    updateDatasetsDetail().catch((error) => reportRequestError(error))
  }, [datasetIdsKey, store])

  return <DatasetsDetailContext value={store}>{children}</DatasetsDetailContext>
}

export default DatasetsDetailProvider
