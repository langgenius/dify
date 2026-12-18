import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { RefObject } from 'react'
import type { KnowledgeRetrievalNodeType } from '../types'
import { produce } from 'immer'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleClient } from '@/service/console'
import { RETRIEVE_TYPE } from '@/types/app'
import { getMultipleRetrievalConfig, getSelectedDatasetsMode } from '../utils'

type ModelIdentity = {
  provider?: string
  model?: string
}

type Params = {
  inputs: KnowledgeRetrievalNodeType
  inputRef: RefObject<KnowledgeRetrievalNodeType>
  setInputs: (inputs: KnowledgeRetrievalNodeType) => void
  payloadRetrievalMode: RETRIEVE_TYPE
  updateDatasetsDetail: (datasets: DatasetDetailWithPartialMembersResponse[]) => void
  fallbackRerankModel: ModelIdentity
}

const useKnowledgeDatasetSelection = ({
  inputs,
  inputRef,
  setInputs,
  payloadRetrievalMode,
  updateDatasetsDetail,
  fallbackRerankModel,
}: Params) => {
  const [selectedDatasets, setSelectedDatasets] = useState<
    DatasetDetailWithPartialMembersResponse[]
  >([])
  const [selectedDatasetsLoaded, setSelectedDatasetsLoaded] = useState(false)
  const [rerankModelOpen, setRerankModelOpen] = useState(false)

  useEffect(() => {
    void (async () => {
      const currentInputs = inputRef.current
      const datasetIds = currentInputs.dataset_ids
      try {
        if (datasetIds.length > 0) {
          const { data: dataSetsWithDetail } = await consoleClient.datasets.get({
            query: { page: 1, ids: datasetIds },
          })
          setSelectedDatasets(dataSetsWithDetail)
        }
        // Only a completed lookup is authoritative: metadata cleanup reads this flag and would
        // otherwise remove saved conditions after a failed load.
        setSelectedDatasetsLoaded(true)
      } catch (error) {
        reportRequestError(error)
      }
    })()
  }, [inputRef])

  const handleOnDatasetsChange = useCallback(
    (newDatasets: DatasetDetailWithPartialMembersResponse[]) => {
      const {
        mixtureHighQualityAndEconomic,
        mixtureInternalAndExternal,
        inconsistentEmbeddingModel,
        allInternal,
        allExternal,
      } = getSelectedDatasetsMode(newDatasets)
      const noMultiModalDatasets = newDatasets.every((dataset) => !dataset.is_multimodal)

      const nextInputs = produce(inputs, (draft) => {
        draft.dataset_ids = newDatasets.map((dataset) => dataset.id)

        const removedFields = selectedDatasets
          .filter((dataset) => !draft.dataset_ids.includes(dataset.id))
          .flatMap((dataset) => dataset.doc_metadata ?? [])
        const retained = newDatasets.find(
          (dataset) => dataset.doc_metadata && inputs.dataset_ids.includes(dataset.id),
        )
        if (removedFields.length && retained) {
          for (const condition of draft.metadata_filtering_conditions?.conditions ?? []) {
            const field = removedFields.find(
              (item) => item.id === condition.metadata_id && item.name === condition.name,
            )
            if (!field) continue
            const replacement = retained.doc_metadata?.find(
              (item) => item.name === field.name && item.type === field.type,
            )
            if (replacement) condition.metadata_id = replacement.id
          }
        }

        if (payloadRetrievalMode === RETRIEVE_TYPE.multiWay && newDatasets.length > 0) {
          draft.multiple_retrieval_config = getMultipleRetrievalConfig(
            draft.multiple_retrieval_config!,
            newDatasets,
            selectedDatasets,
            fallbackRerankModel,
          )
        }

        if (noMultiModalDatasets) draft.query_attachment_selector = []
      })

      updateDatasetsDetail(newDatasets)
      setInputs(nextInputs)
      setSelectedDatasets(newDatasets)

      if (
        (allInternal && (mixtureHighQualityAndEconomic || inconsistentEmbeddingModel)) ||
        mixtureInternalAndExternal ||
        allExternal
      ) {
        setRerankModelOpen(true)
      }
    },
    [
      fallbackRerankModel,
      inputs,
      payloadRetrievalMode,
      selectedDatasets,
      setInputs,
      updateDatasetsDetail,
    ],
  )

  const showImageQueryVarSelector = useMemo(() => {
    return selectedDatasets.some((dataset) => dataset.is_multimodal)
  }, [selectedDatasets])

  return {
    selectedDatasets,
    selectedDatasetsLoaded,
    rerankModelOpen,
    setRerankModelOpen,
    handleOnDatasetsChange,
    showImageQueryVarSelector,
  }
}

export default useKnowledgeDatasetSelection
