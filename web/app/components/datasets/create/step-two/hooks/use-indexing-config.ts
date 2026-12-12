import type { DefaultModel } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { RetrievalConfig } from '@/types/app'
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { checkShowMultiModalTip } from '@/app/components/datasets/settings/utils'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import {
  useDefaultModel,
  useModelListAndDefaultModelAndCurrentProviderAndModel,
} from '@/app/components/header/account-setting/model-provider-page/hooks'
import { IndexingType } from '@/models/datasets'
import { consoleQuery } from '@/service/console'
import { RETRIEVE_METHOD } from '@/types/app'

const buildDefaultRetrievalConfig = (
  rerankingEnable: boolean,
  rerankingProviderName: string,
  rerankingModelName: string,
): RetrievalConfig => ({
  search_method: RETRIEVE_METHOD.semantic,
  reranking_enable: rerankingEnable,
  reranking_model: {
    reranking_provider_name: rerankingProviderName,
    reranking_model_name: rerankingModelName,
  },
  top_k: 3,
  score_threshold_enabled: false,
  score_threshold: 0.5,
})

type UseIndexingConfigOptions = {
  initialIndexType?: IndexingType
  initialEmbeddingModel?: DefaultModel
  initialRetrievalConfig?: RetrievalConfig
  isAPIKeySet: boolean
  hasSetIndexType: boolean
}

export const useIndexingConfig = (options: UseIndexingConfigOptions) => {
  const {
    initialIndexType,
    initialEmbeddingModel,
    initialRetrievalConfig,
    isAPIKeySet,
    hasSetIndexType,
  } = options

  // Rerank model
  const {
    modelList: rerankModelList,
    defaultModel: rerankDefaultModel,
    currentModel: isRerankDefaultModelValid,
  } = useModelListAndDefaultModelAndCurrentProviderAndModel(ModelTypeEnum.rerank)

  // Embedding model list
  const { data: embeddingModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textEmbedding } },
      select: (response) => response.data,
    }),
  )
  const { data: defaultEmbeddingModel } = useDefaultModel(ModelTypeEnum.textEmbedding)

  // Index type state
  const defaultIndexType =
    initialIndexType ?? (isAPIKeySet ? IndexingType.QUALIFIED : IndexingType.ECONOMICAL)
  const [indexType, setIndexType] = useState<IndexingType>(defaultIndexType)
  const [prevDefaultIndexType, setPrevDefaultIndexType] = useState(defaultIndexType)
  if (prevDefaultIndexType !== defaultIndexType) {
    setPrevDefaultIndexType(defaultIndexType)
    setIndexType(defaultIndexType)
  }

  // Embedding model state
  const [embeddingModel, setEmbeddingModel] = useState<DefaultModel>(
    initialEmbeddingModel ?? {
      provider: defaultEmbeddingModel?.provider.provider || '',
      model: defaultEmbeddingModel?.model || '',
    },
  )

  // Retrieval config state
  const hasInitialRetrievalConfig = Boolean(initialRetrievalConfig)
  const rerankingEnable = Boolean(isRerankDefaultModelValid)
  const rerankingProviderName = rerankingEnable ? (rerankDefaultModel?.provider.provider ?? '') : ''
  const rerankingModelName = rerankingEnable ? (rerankDefaultModel?.model ?? '') : ''
  const retrievalSyncKey = hasInitialRetrievalConfig
    ? 'initial'
    : `${rerankingEnable}:${rerankingProviderName}:${rerankingModelName}`
  const [retrievalConfig, setRetrievalConfig] = useState<RetrievalConfig>(
    () =>
      initialRetrievalConfig ??
      buildDefaultRetrievalConfig(rerankingEnable, rerankingProviderName, rerankingModelName),
  )
  const [prevRetrievalSyncKey, setPrevRetrievalSyncKey] = useState(retrievalSyncKey)
  if (prevRetrievalSyncKey !== retrievalSyncKey) {
    setPrevRetrievalSyncKey(retrievalSyncKey)
    if (!hasInitialRetrievalConfig) {
      setRetrievalConfig(
        buildDefaultRetrievalConfig(rerankingEnable, rerankingProviderName, rerankingModelName),
      )
    }
  }

  // Show multimodal tip
  const showMultiModalTip = useMemo(() => {
    return checkShowMultiModalTip({
      embeddingModel,
      rerankingEnable: retrievalConfig.reranking_enable,
      rerankModel: {
        rerankingProviderName: retrievalConfig.reranking_model.reranking_provider_name,
        rerankingModelName: retrievalConfig.reranking_model.reranking_model_name,
      },
      indexMethod: indexType,
      embeddingModelList,
      rerankModelList,
    })
  }, [embeddingModel, retrievalConfig, indexType, embeddingModelList, rerankModelList])

  // Get effective indexing technique
  const getIndexingTechnique = () => initialIndexType || indexType

  return {
    // Index type
    indexType,
    setIndexType,
    hasSetIndexType,
    getIndexingTechnique,

    // Embedding model
    embeddingModel,
    setEmbeddingModel,
    embeddingModelList,
    defaultEmbeddingModel,

    // Retrieval config
    retrievalConfig,
    setRetrievalConfig,
    rerankModelList,
    rerankDefaultModel,
    isRerankDefaultModelValid,

    // Computed
    showMultiModalTip,
  }
}
