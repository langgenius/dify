import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { TrialAppDetailResponse } from '@dify/contracts/api/console/trial-apps/types.gen'
import type { RefObject } from 'react'
import type { ModelAndParameter } from '@/app/components/app/configuration/debug/types'
import type { ConfigurationAppMode } from '@/app/components/app/configuration/hooks/configuration-lifecycle/types'
import type { DebugConfigurationValue } from '@/app/components/app/configuration/hooks/configuration-view-model'
import type { Features as FeaturesData, FileUpload } from '@/app/components/base/features/types'
import type { FormValue } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Collection } from '@/app/components/tools/types'
import type { ExternalDataTool } from '@/models/common'
import type {
  BlockStatus,
  DatasetConfigs,
  ModelConfig,
  PromptConfig,
  PromptItem,
} from '@/models/debug'
import type { PromptVariable } from '@/types/app'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { memo, useMemo } from 'react'
import Config from '@/app/components/app/configuration/config'
import Debug from '@/app/components/app/configuration/debug'
import { FeaturesProvider } from '@/app/components/base/features/context'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { FILE_EXTS } from '@/app/components/base/prompt-editor/constants'
import { ModelFeatureEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useTextGenerationCurrentProviderAndModelAndModelList } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { CollectionType } from '@/app/components/tools/types'
import { selectToolCollections } from '@/app/components/tools/utils/query-select'
import { SupportUploadFileTypes } from '@/app/components/workflow/types'
import {
  ANNOTATION_DEFAULT,
  DEFAULT_AGENT_SETTING,
  DEFAULT_CHAT_PROMPT_CONFIG,
  DEFAULT_COMPLETION_PROMPT_CONFIG,
} from '@/config'
import ConfigContext from '@/context/debug-configuration'
import { PromptMode } from '@/models/debug'
import { consoleQuery } from '@/service/console'
import { tryAppDatasetsQueryOptions } from '@/service/try-app-queries'
import {
  AgentStrategy,
  ModelModeType,
  Resolution,
  RETRIEVE_TYPE,
  TransferMethod,
  TtsAutoPlay,
} from '@/types/app'
import { correctModelProvider, correctToolProvider } from '@/utils'
import { userInputsFormToPromptVariables } from '@/utils/model-config'
import { matchesProviderReference } from '@/utils/provider-reference'
import { basePath } from '@/utils/var'

const EMPTY_INPUTS: Record<string, string> = {}
const EMPTY_COMPLETION_PARAMS: FormValue = {}
const EMPTY_COLLECTION_LIST: Collection[] = []
const EMPTY_ADVANCED_PROMPT: PromptItem[] = []
const EMPTY_SUGGESTED_QUESTIONS: string[] = []
const EMPTY_EXTERNAL_DATA_TOOLS: ExternalDataTool[] = []
const EMPTY_DATASETS: DatasetDetailWithPartialMembersResponse[] = []
const EMPTY_MULTIPLE_MODEL_CONFIGS: ModelAndParameter[] = []
const PREVIEW_MODEL_PARAMETER_PARAMS = {
  setModel: noop,
  onCompletionParamsChange: noop,
}
const DEFAULT_BLOCK_STATUS: BlockStatus = {
  context: false,
  history: false,
  query: false,
}
const DEFAULT_PREV_PROMPT_CONFIG: PromptConfig = {
  prompt_template: '',
  prompt_variables: [],
}
const DEFAULT_DATASET_CONFIGS: DatasetConfigs = {
  retrieval_model: RETRIEVE_TYPE.multiWay,
  reranking_model: {
    reranking_provider_name: '',
    reranking_model_name: '',
  },
  top_k: 4,
  score_threshold_enabled: false,
  score_threshold: 0.7,
  datasets: {
    datasets: [],
  },
}
const DEFAULT_DATASET_CONFIGS_REF: RefObject<DatasetConfigs> = {
  current: DEFAULT_DATASET_CONFIGS,
}
const DEFAULT_DISABLED_CONFIG = { enabled: false }
const DEFAULT_TEXT_TO_SPEECH_CONFIG = {
  enabled: false,
  voice: '',
  language: '',
}
const DEFAULT_ANNOTATION_CONFIG = {
  id: '',
  enabled: false,
  score_threshold: ANNOTATION_DEFAULT.score_threshold,
  embedding_model: {
    embedding_provider_name: '',
    embedding_model_name: '',
  },
}
const DEFAULT_VISION_CONFIG = {
  enabled: false,
  number_limits: 2,
  detail: Resolution.low,
  transfer_methods: [TransferMethod.local_file],
}

type Props = {
  readonly appId: string
  readonly appDetail: TrialAppDetailResponse
}

type AgentToolItem = Extract<ModelConfig['agentConfig']['tools'][number], { tool_name: string }>

const DEFAULT_SYSTEM_PARAMETERS: ModelConfig['system_parameters'] = {
  audio_file_size_limit: 0,
  file_size_limit: 0,
  image_file_size_limit: 0,
  video_file_size_limit: 0,
  workflow_file_upload_limit: 0,
}

const defaultModelConfig: ModelConfig = {
  provider: 'langgenius/openai/openai',
  model_id: 'gpt-3.5-turbo',
  mode: ModelModeType.unset,
  configs: {
    prompt_template: '',
    prompt_variables: [] as PromptVariable[],
  },
  more_like_this: null,
  opening_statement: '',
  suggested_questions: [],
  sensitive_word_avoidance: null,
  speech_to_text: null,
  text_to_speech: null,
  file_upload: null,
  suggested_questions_after_answer: null,
  retriever_resource: null,
  annotation_reply: null,
  system_parameters: DEFAULT_SYSTEM_PARAMETERS,
  dataSets: [],
  agentConfig: DEFAULT_AGENT_SETTING,
}

const isRecord = (value: unknown): value is Record<string, unknown> => {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

const getString = (value: unknown) => {
  return typeof value === 'string' ? value : ''
}

const getBoolean = (value: unknown) => {
  return typeof value === 'boolean' ? value : false
}

const getNumber = (value: unknown, fallback: number) => {
  return typeof value === 'number' ? value : fallback
}

const getOptionalString = (value: unknown) => {
  return typeof value === 'string' ? value : undefined
}

const getStringArray = (value: unknown) => {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : undefined
}

const getTransferMethods = (value: unknown) => {
  if (!Array.isArray(value)) return undefined

  const transferMethods = new Set<string>(Object.values(TransferMethod))
  return value.filter(
    (item): item is TransferMethod => typeof item === 'string' && transferMethods.has(item),
  )
}

const getResolution = (value: unknown) => {
  return value === Resolution.low ? Resolution.low : Resolution.high
}

const normalizeEnabledConfig = (value: unknown): { enabled: boolean } | null => {
  if (!isRecord(value)) return null

  return {
    ...value,
    enabled: getBoolean(value.enabled),
  }
}

const normalizeTextToSpeech = (value: unknown): ModelConfig['text_to_speech'] => {
  if (!isRecord(value)) return null

  const autoPlayValue = getString(value.autoPlay)
  const autoPlay =
    autoPlayValue === TtsAutoPlay.enabled || autoPlayValue === TtsAutoPlay.disabled
      ? autoPlayValue
      : undefined

  return {
    ...value,
    enabled: getBoolean(value.enabled),
    voice: getOptionalString(value.voice),
    language: getOptionalString(value.language),
    ...(autoPlay ? { autoPlay } : {}),
  }
}

const normalizeAnnotationReply = (value: unknown): ModelConfig['annotation_reply'] => {
  if (!isRecord(value)) return null

  const embeddingModel = isRecord(value.embedding_model) ? value.embedding_model : {}
  return {
    ...value,
    id: getString(value.id),
    enabled: getBoolean(value.enabled),
    score_threshold: getNumber(value.score_threshold, ANNOTATION_DEFAULT.score_threshold),
    embedding_model: {
      embedding_provider_name: getString(embeddingModel.embedding_provider_name),
      embedding_model_name: getString(embeddingModel.embedding_model_name),
    },
  }
}

const normalizeModeration = (value: unknown): ModelConfig['sensitive_word_avoidance'] => {
  if (!isRecord(value)) return null

  return {
    ...value,
    enabled: getBoolean(value.enabled),
    type: getOptionalString(value.type),
    config: isRecord(value.config) ? value.config : undefined,
  }
}

const normalizeSuggestedQuestionsAfterAnswer = (
  value: unknown,
): ModelConfig['suggested_questions_after_answer'] => {
  if (!isRecord(value)) return null

  return {
    ...value,
    enabled: getBoolean(value.enabled),
    prompt: getOptionalString(value.prompt),
  }
}

const normalizeFileUploadSection = (value: unknown, includeDetail = false) => {
  if (!isRecord(value)) return undefined

  return {
    ...value,
    enabled: getBoolean(value.enabled),
    number_limits: getNumber(value.number_limits, 0),
    transfer_methods: getTransferMethods(value.transfer_methods),
    ...(includeDetail ? { detail: getResolution(value.detail) } : {}),
  }
}

const normalizeFileUpload = (value: unknown): ModelConfig['file_upload'] => {
  if (!isRecord(value)) return null

  return {
    ...value,
    enabled: getBoolean(value.enabled),
    image: normalizeFileUploadSection(value.image, true),
    document: normalizeFileUploadSection(value.document),
    audio: normalizeFileUploadSection(value.audio),
    video: normalizeFileUploadSection(value.video),
    custom: normalizeFileUploadSection(value.custom),
    allowed_file_types: getStringArray(value.allowed_file_types),
    allowed_file_extensions: getStringArray(value.allowed_file_extensions),
    allowed_file_upload_methods: getTransferMethods(value.allowed_file_upload_methods),
    number_limits: getNumber(value.number_limits, 0),
  }
}

const normalizeExternalDataTools = (
  items?: Record<string, unknown>[],
): NonNullable<ModelConfig['external_data_tools']> => {
  return (
    items?.map(
      (item) =>
        ({
          ...item,
          type: getOptionalString(item.type),
          label: getOptionalString(item.label),
          icon: getOptionalString(item.icon),
          icon_background: getOptionalString(item.icon_background),
          variable: getOptionalString(item.variable),
          enabled: getBoolean(item.enabled),
          config: isRecord(item.config)
            ? {
                ...item.config,
                api_based_extension_id: getOptionalString(item.config.api_based_extension_id),
              }
            : undefined,
        }) as NonNullable<ModelConfig['external_data_tools']>[number],
    ) ?? []
  )
}

const normalizeCollectionType = (value: unknown): AgentToolItem['provider_type'] => {
  const type = getString(value)
  const collectionTypes = new Set<string>(Object.values(CollectionType))
  return collectionTypes.has(type)
    ? (type as AgentToolItem['provider_type'])
    : CollectionType.builtIn
}

const normalizeAgentStrategy = (value: unknown): AgentStrategy => {
  const strategy = getString(value)
  return strategy === AgentStrategy.react || strategy === AgentStrategy.functionCall
    ? strategy
    : DEFAULT_AGENT_SETTING.strategy
}

const getAgentTools = (agentMode: unknown) => {
  if (!isRecord(agentMode) || !Array.isArray(agentMode.tools)) return []

  return agentMode.tools.filter(isRecord)
}

const isEnabledDatasetTool = (tool: Record<string, unknown>) => {
  return isRecord(tool.dataset) && tool.dataset.enabled === true
}

const getDatasetConfigItems = (datasetConfigs: unknown) => {
  if (
    !isRecord(datasetConfigs) ||
    !isRecord(datasetConfigs.datasets) ||
    !Array.isArray(datasetConfigs.datasets.datasets)
  )
    return []

  return datasetConfigs.datasets.datasets.filter(isRecord)
}

const getDatasetId = (value: Record<string, unknown>) => {
  if (typeof value.id === 'string') return value.id

  if (isRecord(value.dataset) && typeof value.dataset.id === 'string') return value.dataset.id

  return null
}

const normalizeExternalDataToolFormItem = (item: Record<string, unknown>) => {
  return {
    external_data_tool: {
      variable: getString(item.variable),
      label: getString(item.label),
      enabled: getBoolean(item.enabled),
      type: getString(item.type),
      config: isRecord(item.config) ? item.config : undefined,
      required: true,
      icon: getString(item.icon),
      icon_background: getString(item.icon_background),
    },
  }
}

const normalizeAgentTool = (
  tool: Record<string, unknown>,
  deletedTools: TrialAppDetailResponse['deleted_tools'] | undefined,
  collectionList: Collection[] | undefined,
): AgentToolItem => {
  const providerId = getString(tool.provider_id)
  const providerName = getString(tool.provider_name)
  const providerType = normalizeCollectionType(tool.provider_type)
  const toolName = getString(tool.tool_name)
  const toolInCollectionList = collectionList?.find((c) => matchesProviderReference(c, providerId))

  return {
    ...tool,
    provider_id:
      providerType === CollectionType.builtIn
        ? correctToolProvider(providerName, !!toolInCollectionList)
        : providerId,
    provider_name:
      providerType === CollectionType.builtIn
        ? correctToolProvider(providerName, !!toolInCollectionList)
        : providerName,
    provider_type: providerType,
    tool_name: toolName,
    tool_label: getString(tool.tool_label) || toolName,
    tool_parameters: isRecord(tool.tool_parameters) ? tool.tool_parameters : {},
    enabled: getBoolean(tool.enabled),
    isDeleted: deletedTools?.some(
      (deletedTool) => deletedTool.provider_id === providerId && deletedTool.tool_name === toolName,
    ),
    notAuthor: toolInCollectionList?.is_team_authorization === false,
    credential_id: getOptionalString(tool.credential_id),
  }
}

const toConfigurationAppMode = (mode: string): ConfigurationAppMode =>
  mode === 'agent-chat' || mode === 'completion' ? mode : 'chat'

const selectToolCollectionsWithBasePath = (
  ...args: Parameters<typeof selectToolCollections>
): Collection[] => {
  const list = selectToolCollections(...args)
  if (!basePath) return list
  return list.map((item) => ({
    ...item,
    icon:
      typeof item.icon === 'string' && !item.icon.includes(basePath)
        ? `${basePath}${item.icon}`
        : item.icon,
  }))
}

const BasicAppPreview = ({ appId, appDetail }: Props) => {
  const isBelowSm = useMediaQuery('(width < 40rem)', {})

  const { data: collectionList = EMPTY_COLLECTION_LIST, isLoading: isLoadingToolProviders } =
    useQuery(
      consoleQuery.workspaces.current.toolProviders.get.queryOptions({
        input: { query: {} },
        select: selectToolCollectionsWithBasePath,
      }),
    )
  const datasetIds = (() => {
    const modelConfig = appDetail.model_config
    if (!modelConfig) return []

    const agentDatasetTools = getAgentTools(modelConfig.agent_mode).filter(isEnabledDatasetTool)
    const datasetConfigItems = getDatasetConfigItems(modelConfig.dataset_configs)
    const datasets = agentDatasetTools.length > 0 ? agentDatasetTools : datasetConfigItems

    if (datasets?.length && datasets?.length > 0)
      return datasets.map(getDatasetId).filter((id): id is string => !!id)

    return []
  })()
  const { data: dataSetData, isLoading: isLoadingDatasets } = useQuery(
    tryAppDatasetsQueryOptions(appId, datasetIds),
  )
  const isLoading = isLoadingDatasets || isLoadingToolProviders

  const modelConfig: ModelConfig = useMemo(() => {
    const rawModelConfig = appDetail.model_config
    if (isLoading || !rawModelConfig?.model) return defaultModelConfig

    const model = rawModelConfig.model
    const resolvedMode =
      model.mode === ModelModeType.chat || model.mode === ModelModeType.completion
        ? model.mode
        : ModelModeType.unset

    const agentMode = isRecord(rawModelConfig.agent_mode) ? rawModelConfig.agent_mode : {}
    const newModelConfig: ModelConfig = {
      provider: correctModelProvider(model.provider),
      model_id: model.name,
      mode: resolvedMode,
      configs: {
        prompt_template: rawModelConfig.pre_prompt || '',
        prompt_variables: userInputsFormToPromptVariables(
          [
            ...(rawModelConfig.user_input_form || []),
            ...(rawModelConfig.external_data_tools?.length
              ? rawModelConfig.external_data_tools.map(normalizeExternalDataToolFormItem)
              : []),
          ],
          rawModelConfig.dataset_query_variable ?? undefined,
        ),
      },
      more_like_this: normalizeEnabledConfig(rawModelConfig.more_like_this),
      opening_statement: rawModelConfig.opening_statement ?? '',
      suggested_questions: rawModelConfig.suggested_questions ?? [],
      sensitive_word_avoidance: normalizeModeration(rawModelConfig.sensitive_word_avoidance),
      speech_to_text: normalizeEnabledConfig(rawModelConfig.speech_to_text),
      text_to_speech: normalizeTextToSpeech(rawModelConfig.text_to_speech),
      file_upload: normalizeFileUpload(rawModelConfig.file_upload),
      suggested_questions_after_answer: normalizeSuggestedQuestionsAfterAnswer(
        rawModelConfig.suggested_questions_after_answer,
      ),
      retriever_resource: normalizeEnabledConfig(rawModelConfig.retriever_resource),
      annotation_reply: normalizeAnnotationReply(rawModelConfig.annotation_reply),
      external_data_tools: normalizeExternalDataTools(rawModelConfig.external_data_tools),
      system_parameters: DEFAULT_SYSTEM_PARAMETERS,
      dataSets: dataSetData?.data ?? EMPTY_DATASETS,
      agentConfig:
        appDetail.mode === 'agent-chat'
          ? {
              max_iteration: DEFAULT_AGENT_SETTING.max_iteration,
              // remove dataset
              enabled: true, // modelConfig.agent_mode?.enabled is not correct. old app: the value of app with dataset's is always true
              strategy: normalizeAgentStrategy(agentMode.strategy),
              tools: getAgentTools(rawModelConfig.agent_mode)
                .filter((tool) => {
                  return !tool.dataset
                })
                .map((tool) => normalizeAgentTool(tool, appDetail.deleted_tools, collectionList)),
            }
          : DEFAULT_AGENT_SETTING,
    }
    return newModelConfig
  }, [
    appDetail.deleted_tools,
    appDetail.mode,
    appDetail.model_config,
    collectionList,
    dataSetData?.data,
    isLoading,
  ])
  const mode = toConfigurationAppMode(appDetail.mode)
  // const isChatApp = ['chat', 'advanced-chat', 'agent-chat'].includes(mode!)

  // chat configuration
  const promptMode =
    modelConfig?.prompt_type === PromptMode.advanced ? PromptMode.advanced : PromptMode.simple
  const isAdvancedMode = promptMode === PromptMode.advanced
  const isAgent = mode === 'agent-chat'

  const { currentModel: currModel } = useTextGenerationCurrentProviderAndModelAndModelList({
    provider: modelConfig.provider,
    model: modelConfig.model_id,
  })

  const isShowVisionConfig = !!currModel?.features?.includes(ModelFeatureEnum.vision)
  const isShowDocumentConfig = !!currModel?.features?.includes(ModelFeatureEnum.document)
  const isShowAudioConfig = !!currModel?.features?.includes(ModelFeatureEnum.audio)
  const isAllowVideoUpload = !!currModel?.features?.includes(ModelFeatureEnum.video)

  const featuresData: FeaturesData = useMemo(() => {
    return {
      moreLikeThis: modelConfig.more_like_this || { enabled: false },
      opening: {
        enabled: !!modelConfig.opening_statement,
        opening_statement: modelConfig.opening_statement || '',
        suggested_questions: modelConfig.suggested_questions || [],
      },
      moderation: modelConfig.sensitive_word_avoidance || { enabled: false },
      speech2text: modelConfig.speech_to_text || { enabled: false },
      text2speech: modelConfig.text_to_speech || { enabled: false },
      file: {
        image: {
          detail: modelConfig.file_upload?.image?.detail || Resolution.high,
          enabled: !!modelConfig.file_upload?.image?.enabled,
          number_limits: modelConfig.file_upload?.image?.number_limits || 3,
          transfer_methods: modelConfig.file_upload?.image?.transfer_methods || [
            'local_file',
            'remote_url',
          ],
        },
        enabled: !!(modelConfig.file_upload?.enabled || modelConfig.file_upload?.image?.enabled),
        allowed_file_types: modelConfig.file_upload?.allowed_file_types || [],
        allowed_file_extensions:
          modelConfig.file_upload?.allowed_file_extensions ||
          [
            ...(FILE_EXTS[SupportUploadFileTypes.image] ?? []),
            ...(FILE_EXTS[SupportUploadFileTypes.video] ?? []),
          ].map((ext) => `.${ext}`),
        allowed_file_upload_methods: modelConfig.file_upload?.allowed_file_upload_methods ||
          modelConfig.file_upload?.image?.transfer_methods || ['local_file', 'remote_url'],
        number_limits:
          modelConfig.file_upload?.number_limits ||
          modelConfig.file_upload?.image?.number_limits ||
          3,
        fileUploadConfig: {},
      } as FileUpload,
      suggested: modelConfig.suggested_questions_after_answer || { enabled: false },
      citation: modelConfig.retriever_resource || { enabled: false },
      annotationReply: modelConfig.annotation_reply || { enabled: false },
    }
  }, [modelConfig])

  const value = useMemo<DebugConfigurationValue>(() => {
    const chatPromptConfig = modelConfig.chat_prompt_config || DEFAULT_CHAT_PROMPT_CONFIG
    const completionPromptConfig =
      modelConfig.completion_prompt_config || DEFAULT_COMPLETION_PROMPT_CONFIG

    return {
      readonly: true,
      appId,
      onOpenFeatures: noop,
      isTrailFinished: false,
      mode,
      modelModeType: modelConfig.mode,
      promptMode,
      isAdvancedMode,
      isAgent,
      isOpenAI: false,
      isFunctionCall: false,
      collectionList,
      setPromptMode: noop,
      canReturnToSimpleMode: false,
      setCanReturnToSimpleMode: noop,
      chatPromptConfig,
      completionPromptConfig,
      currentAdvancedPrompt: EMPTY_ADVANCED_PROMPT,
      setCurrentAdvancedPrompt: noop,
      conversationHistoriesRole: completionPromptConfig.conversation_histories_role,
      showHistoryModal: noop,
      setConversationHistoriesRole: noop,
      hasSetBlockStatus: DEFAULT_BLOCK_STATUS,
      conversationId: '',
      introduction: '',
      setIntroduction: noop,
      suggestedQuestions: modelConfig.suggested_questions || EMPTY_SUGGESTED_QUESTIONS,
      setSuggestedQuestions: noop,
      setConversationId: noop,
      controlClearChatMessage: 0,
      setControlClearChatMessage: noop,
      prevPromptConfig: DEFAULT_PREV_PROMPT_CONFIG,
      setPrevPromptConfig: noop,
      moreLikeThisConfig: modelConfig.more_like_this || DEFAULT_DISABLED_CONFIG,
      setMoreLikeThisConfig: noop,
      suggestedQuestionsAfterAnswerConfig:
        modelConfig.suggested_questions_after_answer || DEFAULT_DISABLED_CONFIG,
      setSuggestedQuestionsAfterAnswerConfig: noop,
      speechToTextConfig: modelConfig.speech_to_text || DEFAULT_DISABLED_CONFIG,
      setSpeechToTextConfig: noop,
      textToSpeechConfig: modelConfig.text_to_speech || DEFAULT_TEXT_TO_SPEECH_CONFIG,
      setTextToSpeechConfig: noop,
      citationConfig: modelConfig.retriever_resource || DEFAULT_DISABLED_CONFIG,
      setCitationConfig: noop,
      annotationConfig: modelConfig.annotation_reply || DEFAULT_ANNOTATION_CONFIG,
      setAnnotationConfig: noop,
      moderationConfig: modelConfig.sensitive_word_avoidance || DEFAULT_DISABLED_CONFIG,
      setModerationConfig: noop,
      externalDataToolsConfig: modelConfig.external_data_tools ?? EMPTY_EXTERNAL_DATA_TOOLS,
      setExternalDataToolsConfig: noop,
      formattingChanged: false,
      setFormattingChanged: noop,
      inputs: EMPTY_INPUTS,
      setInputs: noop,
      query: '',
      setQuery: noop,
      completionParams: EMPTY_COMPLETION_PARAMS,
      setCompletionParams: noop,
      modelConfig,
      setModelConfig: noop,
      showSelectDataSet: noop,
      dataSets: modelConfig.dataSets,
      setDataSets: noop,
      datasetConfigs: DEFAULT_DATASET_CONFIGS,
      datasetConfigsRef: DEFAULT_DATASET_CONFIGS_REF,
      setDatasetConfigs: noop,
      hasSetContextVar: true,
      isShowVisionConfig,
      visionConfig: DEFAULT_VISION_CONFIG,
      setVisionConfig: noop,
      isAllowVideoUpload,
      isShowDocumentConfig,
      isShowAudioConfig,
      rerankSettingModalOpen: false,
      setRerankSettingModalOpen: noop,
    }
  }, [
    appId,
    collectionList,
    isAdvancedMode,
    isAgent,
    isAllowVideoUpload,
    isShowAudioConfig,
    isShowDocumentConfig,
    isShowVisionConfig,
    mode,
    modelConfig,
    promptMode,
  ])

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <LoadingPlaceholder />
      </div>
    )
  }
  return (
    <ConfigContext value={value}>
      <FeaturesProvider features={featuresData}>
        <div className="flex size-full flex-col bg-components-panel-on-panel-item-bg">
          <div className="relative flex h-50 grow">
            <div className="flex size-full shrink-0 flex-col sm:w-1/2">
              <Config />
            </div>
            {!isBelowSm && (
              <div
                className="relative flex h-full w-1/2 grow flex-col overflow-y-auto"
                style={{ borderColor: 'rgba(0, 0, 0, 0.02)' }}
              >
                <div className="flex grow flex-col rounded-ss-2xl border-s-[0.5px] border-t-[0.5px] border-components-panel-border bg-chatbot-bg">
                  <Debug
                    isPreview
                    onSetting={noop}
                    inputs={EMPTY_INPUTS}
                    modelParameterParams={PREVIEW_MODEL_PARAMETER_PARAMS}
                    debugWithMultipleModel={false}
                    multipleModelConfigs={EMPTY_MULTIPLE_MODEL_CONFIGS}
                    onMultipleModelConfigsChange={noop}
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      </FeaturesProvider>
    </ConfigContext>
  )
}
export default memo(BasicAppPreview)
