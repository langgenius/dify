import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { IconPickerValue } from '@/app/components/base/icon-picker'
import type { DefaultModel } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type {
  GraphIndexSetting as GraphIndexSettingType,
  IconInfo,
  SummaryIndexSetting as SummaryIndexSettingType,
} from '@/models/datasets'
import type { RetrievalConfig } from '@/types/app'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  isReRankModelSelected,
  normalizeRetrievalConfigForSave,
} from '@/app/components/datasets/common/check-rerank-model'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { toast } from '@/app/notifications'
import { useDatasetDetailContext } from '@/context/dataset-detail'
import { permissionContextAtom } from '@/context/permission-state'
import { PermissionLevel } from '@/models/permission'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { getErrorMessage } from '@/utils/error-message'
import { getDatasetACLCapabilities } from '@/utils/permission'
import {
  toGraphIndexSetting,
  toIconInfo,
  toRetrievalConfig,
  toSummaryIndexSetting,
} from '../../../dataset-fields'
import { checkShowMultiModalTip } from '../../utils'

const DEFAULT_APP_ICON: IconInfo = {
  icon_type: 'emoji',
  icon: '📙',
  icon_background: '#FFF4ED',
  icon_url: '',
}

export const useFormState = (currentDataset: DatasetDetailWithPartialMembersResponse) => {
  const { t } = useTranslation(['appDebug', 'common', 'datasetSettings'])
  const { mutateDatasetRes: mutateDatasets } = useDatasetDetailContext()
  const permissionContext = useAtomValue(permissionContextAtom)
  const datasetACLCapabilities = useMemo(
    () => getDatasetACLCapabilities(currentDataset, permissionContext),
    [currentDataset, permissionContext],
  )
  const canEditSettings = datasetACLCapabilities.canEdit

  // Basic form state
  const [loading, setLoading] = useState(false)
  const [name, setName] = useState(currentDataset?.name ?? '')
  const [description, setDescription] = useState(currentDataset?.description ?? '')

  // Icon state
  const [iconInfo, setIconInfo] = useState(
    toIconInfo(currentDataset?.icon_info) ?? DEFAULT_APP_ICON,
  )

  // Permission state
  const [permission, setPermission] = useState<PermissionLevel | undefined>(
    currentDataset.permission,
  )
  const [selectedMemberIDs, setSelectedMemberIDs] = useState<string[]>(
    currentDataset?.partial_member_list || [],
  )

  // External retrieval state
  const [topK, setTopK] = useState(currentDataset?.external_retrieval_model?.top_k ?? 2)
  const [scoreThreshold, setScoreThreshold] = useState(
    currentDataset?.external_retrieval_model?.score_threshold ?? 0.5,
  )
  const [scoreThresholdEnabled, setScoreThresholdEnabled] = useState(
    currentDataset?.external_retrieval_model?.score_threshold_enabled ?? false,
  )

  // Indexing and retrieval state
  const [indexMethod, setIndexMethod] = useState(currentDataset?.indexing_technique ?? undefined)
  const [keywordNumber, setKeywordNumber] = useState(currentDataset?.keyword_number ?? 10)
  const [retrievalConfig, setRetrievalConfig] = useState<RetrievalConfig>(() =>
    toRetrievalConfig(currentDataset.retrieval_model_dict),
  )
  const [embeddingModel, setEmbeddingModel] = useState<DefaultModel>(
    currentDataset?.embedding_model
      ? {
          provider: currentDataset.embedding_model_provider ?? '',
          model: currentDataset.embedding_model,
        }
      : {
          provider: '',
          model: '',
        },
  )

  // Summary index state
  const [summaryIndexSetting, setSummaryIndexSetting] = useState<
    SummaryIndexSettingType | undefined
  >(
    () =>
      currentDataset.summary_index_setting &&
      toSummaryIndexSetting(currentDataset.summary_index_setting),
  )

  // Knowledge graph index state
  const [graphIndexSetting, setGraphIndexSetting] = useState<GraphIndexSettingType | undefined>(
    () =>
      currentDataset.graph_index_setting && toGraphIndexSetting(currentDataset.graph_index_setting),
  )

  // Model lists
  const { data: rerankModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.rerank } },
      select: (response) => response.data,
    }),
  )
  const { data: embeddingModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textEmbedding } },
      select: (response) => response.data,
    }),
  )
  const { data: membersData } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )
  const queryClient = useQueryClient()
  // The handler reports the failure itself.
  const { mutateAsync: updateDataset } = useMutation(
    consoleQuery.datasets.byDatasetId.patch.mutationOptions({ meta: { errorToast: false } }),
  )
  const invalidDatasetList = useCallback(() => {
    void invalidateQueryKeys(queryClient, [consoleQuery.datasets.get.key()])
  }, [queryClient])

  // Derive member list from API data
  const memberList = useMemo<AccountWithRoleResponse[]>(() => {
    return membersData?.accounts ?? []
  }, [membersData])

  const handleSelectAppIcon = useCallback((icon: IconPickerValue) => {
    const newIconInfo: IconInfo = {
      icon_type: icon.type,
      icon: icon.type === 'emoji' ? icon.icon : icon.fileId,
      icon_background: icon.type === 'emoji' ? icon.background : undefined,
      icon_url: icon.type === 'emoji' ? undefined : icon.url,
    }
    setIconInfo(newIconInfo)
  }, [])

  // External retrieval settings handler
  const handleSettingsChange = useCallback(
    (data: { top_k?: number; score_threshold?: number; score_threshold_enabled?: boolean }) => {
      if (data.top_k !== undefined) setTopK(data.top_k)
      if (data.score_threshold !== undefined) setScoreThreshold(data.score_threshold)
      if (data.score_threshold_enabled !== undefined)
        setScoreThresholdEnabled(data.score_threshold_enabled)
    },
    [],
  )

  // Summary index setting handler
  const handleSummaryIndexSettingChange = useCallback((payload: SummaryIndexSettingType) => {
    setSummaryIndexSetting((prev) => ({ ...prev, ...payload }))
  }, [])

  // Knowledge graph setting handler
  const handleGraphIndexSettingChange = useCallback((payload: GraphIndexSettingType) => {
    setGraphIndexSetting((prev) => ({ ...prev, ...payload }))
  }, [])

  // Save handler
  const handleSave = async () => {
    if (!canEditSettings) return

    if (loading) return

    if (!name?.trim()) {
      toast.error(t(($) => $['form.nameError'], { ns: 'datasetSettings' }))
      return
    }

    if (!isReRankModelSelected({ rerankModelList, retrievalConfig, indexMethod })) {
      toast.error(t(($) => $['datasetConfig.rerankModelRequired'], { ns: 'appDebug' }))
      return
    }

    // An external knowledge base indexes nothing locally, so there is no graph
    // to build: the control is hidden and the field is never sent.
    const supportsGraphIndex = currentDataset?.provider !== 'external'

    // Extraction cannot run without a model, and silently indexing nothing would
    // look like the graph feature is broken rather than unconfigured.
    if (
      supportsGraphIndex &&
      graphIndexSetting?.enabled &&
      (!graphIndexSetting.model_name || !graphIndexSetting.model_provider_name)
    ) {
      toast.error(t(($) => $['form.graphIndex.modelRequired'], { ns: 'datasetSettings' }))
      return
    }

    const configWithEmbeddingModel = retrievalConfig.weights
      ? {
          ...retrievalConfig,
          weights: {
            ...retrievalConfig.weights,
            vector_setting: {
              ...retrievalConfig.weights.vector_setting,
              embedding_provider_name: embeddingModel.provider || '',
              embedding_model_name: embeddingModel.model || '',
            },
          },
        }
      : retrievalConfig

    // Hybrid Search renders no rerank on/off switch, so `reranking_enable` is only ever written
    // when the retrieval method is switched. Derive it from the selected rerank model on save.
    const retrievalConfigForSave = normalizeRetrievalConfigForSave(configWithEmbeddingModel)

    try {
      setLoading(true)
      const body: Record<string, unknown> = {
        name,
        icon_info: iconInfo,
        doc_form: currentDataset?.doc_form,
        description,
        permission,
        indexing_technique: indexMethod,
        retrieval_model: {
          ...retrievalConfigForSave,
          score_threshold: retrievalConfigForSave.score_threshold_enabled
            ? retrievalConfigForSave.score_threshold
            : 0,
        },
        embedding_model: embeddingModel.model,
        embedding_model_provider: embeddingModel.provider,
        keyword_number: keywordNumber,
        summary_index_setting: summaryIndexSetting,
      }

      if (supportsGraphIndex) body.graph_index_setting = graphIndexSetting

      if (currentDataset.provider === 'external') {
        body.external_knowledge_id = currentDataset.external_knowledge_info?.external_knowledge_id
        body.external_knowledge_api_id =
          currentDataset.external_knowledge_info?.external_knowledge_api_id
        body.external_retrieval_model = {
          top_k: topK,
          score_threshold: scoreThreshold,
          score_threshold_enabled: scoreThresholdEnabled,
        }
      }

      if (permission === PermissionLevel.partialMembers) {
        body.partial_member_list = selectedMemberIDs.map((id) => {
          return {
            user_id: id,
            role: memberList.find((member) => member.id === id)?.role,
          }
        })
      }

      await updateDataset({ params: { dataset_id: currentDataset.id }, body })
      toast.success(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' }))

      if (mutateDatasets) {
        await mutateDatasets()
        invalidDatasetList()
      }
    } catch (error) {
      toast.error(
        getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
    } finally {
      setLoading(false)
    }
  }

  // Computed values
  const showMultiModalTip = useMemo(() => {
    return checkShowMultiModalTip({
      embeddingModel,
      rerankingEnable: retrievalConfig.reranking_enable,
      rerankModel: {
        rerankingProviderName: retrievalConfig.reranking_model.reranking_provider_name,
        rerankingModelName: retrievalConfig.reranking_model.reranking_model_name,
      },
      indexMethod,
      embeddingModelList,
      rerankModelList,
    })
  }, [
    embeddingModel,
    rerankModelList,
    retrievalConfig.reranking_enable,
    retrievalConfig.reranking_model,
    embeddingModelList,
    indexMethod,
  ])

  return {
    // Context values
    currentDataset,
    canEditSettings,

    // Loading state
    loading,

    // Basic form
    name,
    setName,
    description,
    setDescription,

    // Icon
    iconInfo,
    handleSelectAppIcon,

    // Permission
    permission,
    setPermission,
    selectedMemberIDs,
    setSelectedMemberIDs,
    memberList,

    // External retrieval
    topK,
    scoreThreshold,
    scoreThresholdEnabled,
    handleSettingsChange,

    // Indexing and retrieval
    indexMethod,
    setIndexMethod,
    keywordNumber,
    setKeywordNumber,
    retrievalConfig,
    setRetrievalConfig,
    embeddingModel,
    setEmbeddingModel,
    embeddingModelList,

    // Summary index
    summaryIndexSetting,
    handleSummaryIndexSettingChange,

    // Knowledge graph index
    graphIndexSetting,
    handleGraphIndexSettingChange,

    // Computed
    showMultiModalTip,

    // Actions
    handleSave,
  }
}
