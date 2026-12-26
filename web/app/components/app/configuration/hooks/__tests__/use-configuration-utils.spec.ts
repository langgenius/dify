// @vitest-environment node

import type { TFunction } from 'i18next'
import type { VisionSettings } from '@/types/app'
import { zAppModelConfigPayload } from '@dify/contracts/api/console/apps/zod.gen'
import { DEFAULT_CHAT_PROMPT_CONFIG, DEFAULT_COMPLETION_PROMPT_CONFIG } from '@/config'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { createAppDetailFixture, createAppModelConfigFixture } from '@/test/fixtures/app'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import {
  createDatasetConfigsFixture,
  createModelConfigFixture,
} from '@/test/fixtures/debug-configuration'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { withSelectorKey } from '@/test/i18n-mock'
import {
  AgentStrategy,
  ModelModeType,
  Resolution,
  RETRIEVE_TYPE,
  TransferMethod,
} from '@/types/app'
import { buildConfigurationFeaturesData } from '../../utils'
import {
  buildConfigurationDatasetConfigs,
  createDatasetSelectHandler,
} from '../configuration-lifecycle/dataset'
import { loadConfigurationState } from '../configuration-lifecycle/load'
import { createModelChangeHandler } from '../configuration-lifecycle/model'
import { buildPublishBody, createPublishHandler } from '../configuration-lifecycle/publish'
import { buildPublishedConfig } from '../configuration-lifecycle/published-config'

const mockFetchAppDetailDirect = vi.fn()
const mockFetchDatasets = vi.fn()
const mockFetchCollectionList = vi.fn()
const mockFetchAndMergeValidCompletionParams = vi.fn()
const mockToastError = vi.fn()
const mockToastSuccess = vi.fn()
const mockToastWarning = vi.fn()
const t = withSelectorKey((key: string) => key) as TFunction<
  ['appDebug', 'common', 'modelProvider']
>

const baseVisionConfig: VisionSettings = {
  enabled: false,
  number_limits: 1,
  detail: Resolution.high,
  transfer_methods: [TransferMethod.remote_url],
}

vi.mock('@/service/console', () => ({
  consoleClient: {
    apps: { byAppId: { get: (...args: unknown[]) => mockFetchAppDetailDirect(...args) } },
    datasets: { get: (...args: unknown[]) => mockFetchDatasets(...args) },
    workspaces: {
      current: {
        toolProviders: { get: (...args: unknown[]) => mockFetchCollectionList(...args) },
      },
    },
  },
}))

vi.mock('@/utils/completion-params', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/utils/completion-params')>()),
  fetchAndMergeValidCompletionParams: (...args: unknown[]) =>
    mockFetchAndMergeValidCompletionParams(...args),
}))

vi.mock('@/app/components/app/configuration/toast', () => ({
  toast: {
    error: (...args: unknown[]) => mockToastError(...args),
    success: (...args: unknown[]) => mockToastSuccess(...args),
    warning: (...args: unknown[]) => mockToastWarning(...args),
  },
}))

describe('useConfiguration utils', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('should preserve persisted settings when loading and publishing without edits', async () => {
    const chatPrompt = {
      prompt: [{ role: 'tool', text: 'Tool result', name: 'lookup' }],
      vendor: { version: 1 },
    }
    const completionPrompt = {
      prompt: { text: 'Complete this', prefix: 'custom' },
      conversation_histories_role: {
        user_prefix: 'User',
        assistant_prefix: 'Assistant',
        separator: '\n',
      },
    }
    const agentMode = {
      enabled: true,
      strategy: 'react' as const,
      prompt: { first_prompt: 'Plan', next_iteration: 'Continue' },
      extension: { flags: [true, 'custom'] },
      tools: [
        { google_search: { enabled: true } },
        {
          enabled: true,
          provider_id: 'custom-tool',
          provider_type: 'api' as const,
          provider_name: 'custom-tool',
          tool_name: 'lookup',
          tool_parameters: { nested: { count: 2 } },
          extension: { protocol: 'custom' },
        },
      ],
    }
    const externalTools = [
      {
        enabled: true as const,
        type: 'custom',
        variable: 'lookup',
        config: { options: { retries: 2, flags: [true, 'fast'] } },
      },
    ]
    mockFetchCollectionList.mockResolvedValue([])
    mockFetchAppDetailDirect.mockResolvedValue(
      createAppDetailFixture({
        mode: 'agent-chat' as const,
        model_config: createAppModelConfigFixture({
          model: {
            provider: 'langgenius/openai/openai',
            name: 'gpt-4o',
            mode: 'chat',
            completion_params: { temperature: 0.7 },
          },
          prompt_type: 'advanced',
          chat_prompt_config: chatPrompt,
          completion_prompt_config: completionPrompt,
          agent_mode: agentMode,
          external_data_tools: externalTools,
          file_upload: {
            enabled: true,
            allowed_file_upload_methods: ['datasource_file', 'tool_file'],
            image: { enabled: true, transfer_methods: ['datasource_file', 'tool_file'] },
          },
          dataset_configs: {
            retrieval_model: 'multiple',
            metadata_filtering_conditions: {
              logical_operator: 'and',
              conditions: [
                { id: 'tags', name: 'tags', comparison_operator: 'in', value: ['a', 'b'] },
              ],
            },
          },
        }),
      }),
    )

    const loaded = await loadConfigurationState({ appId: 'app-1' })
    const published = loaded.publishedConfig
    const body = buildPublishBody({
      chatPromptConfig: published.chatPromptConfig,
      completionParams: published.completionParams,
      completionPromptConfig: published.completionPromptConfig,
      dataSets: [],
      datasetConfigs: published.datasetConfigs,
      externalDataToolsConfig: published.externalDataToolsConfig,
      features: buildConfigurationFeaturesData(published.modelConfig, undefined),
      isAdvancedMode: true,
      isFunctionCall: false,
      modelConfig: published.modelConfig,
      modelId: published.modelConfig.model_id,
      modelProvider: published.modelConfig.provider,
      promptMode: published.promptMode,
      promptVariables: published.modelConfig.configs.prompt_variables,
      promptTemplate: published.modelConfig.configs.prompt_template,
      resolvedModelModeType: published.modelConfig.mode,
    })
    expect(zAppModelConfigPayload.parse(body)).toEqual(body)
    expect(body.completion_prompt_config?.prompt).not.toHaveProperty('role')
    expect(body.chat_prompt_config).toEqual(chatPrompt)
    expect(body.completion_prompt_config).toEqual(completionPrompt)
    expect(body.agent_mode).toEqual(
      expect.objectContaining({ prompt: agentMode.prompt, extension: agentMode.extension }),
    )
    expect(body.agent_mode.tools).toEqual(
      expect.arrayContaining(agentMode.tools.map((tool) => expect.objectContaining(tool))),
    )
    expect(body.external_data_tools).toEqual(externalTools)
    expect(loaded.externalDataToolsConfig).toEqual(published.externalDataToolsConfig)
    expect(body.file_upload.allowed_file_upload_methods).toEqual(['datasource_file', 'tool_file'])
    expect(body.file_upload.image?.transfer_methods).toEqual(['datasource_file', 'tool_file'])
    expect(body.dataset_configs.metadata_filtering_conditions?.conditions?.[0]?.value).toEqual([
      'a',
      'b',
    ])
    expect(body).not.toHaveProperty('system_parameters')
  })

  it('should build the published config with external tools and agent metadata', () => {
    const publishedConfig = buildPublishedConfig({
      backendModelConfig: createAppModelConfigFixture({
        pre_prompt: 'hello {{name}}',
        user_input_form: [
          {
            'text-input': {
              variable: 'name',
              label: 'Name',
              required: true,
            },
          },
        ],
        dataset_query_variable: '',
        more_like_this: { enabled: true },
        opening_statement: 'hello',
        suggested_questions: ['how are you?'],
        sensitive_word_avoidance: { enabled: false },
        speech_to_text: { enabled: false },
        text_to_speech: { enabled: false, voice: '', language: '' },
        file_upload: {},
        suggested_questions_after_answer: { enabled: false },
        retriever_resource: { enabled: false },
        annotation_reply: { enabled: false },
        external_data_tools: [
          {
            enabled: true,
            icon: 'icon',
            icon_background: '#fff',
            label: 'Search',
            type: 'search',
            variable: 'search',
            config: {},
          },
        ],
        dataset_configs: {
          retrieval_model: 'multiple',
          datasets: { datasets: [] },
        },
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o',
          mode: ModelModeType.chat,
          completion_params: { temperature: 0.7 },
        },
        agent_mode: {
          enabled: false,
          strategy: AgentStrategy.react,
          tools: [
            {
              enabled: true,
              provider_id: 'tool-1',
              provider_name: 'builtin/search',
              provider_type: 'builtin',
              tool_name: 'search',
              tool_parameters: {},
            },
          ],
        },
      }),
      collectionList: [
        {
          id: 'tool-1',
          name: 'Search',
          author: 'Dify',
          description: { en_US: 'Search', zh_Hans: 'Search' },
          icon: '',
          label: { en_US: 'Search', zh_Hans: 'Search' },
          type: 'builtin',
          team_credentials: {},
          allow_delete: false,
          labels: [],
          is_team_authorization: false,
        },
      ],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        retrieval_model: RETRIEVE_TYPE.multiWay,
        top_k: 4,
      }),
      deletedTools: [{ type: 'tool', provider_id: 'tool-1', tool_name: 'search' }],
      mode: 'agent-chat' as const,
      nextDataSets: [createDatasetFixture({ id: 'dataset-1' })],
    })

    expect(publishedConfig.completionParams).toEqual({ temperature: 0.7 })
    expect(publishedConfig.datasetConfigs.top_k).toBe(4)
    expect(publishedConfig.promptMode).toBe('simple')
    expect(publishedConfig.externalDataToolsConfig).toHaveLength(1)
    expect(publishedConfig.modelConfig).toEqual(
      expect.objectContaining({
        dataSets: [createDatasetFixture({ id: 'dataset-1' })],
        mode: ModelModeType.chat,
        model_id: 'gpt-4o',
        more_like_this: { enabled: true },
        opening_statement: 'hello',
        provider: 'langgenius/openai/openai',
        suggested_questions: ['how are you?'],
      }),
    )
    expect(publishedConfig.modelConfig.configs.prompt_variables).toHaveLength(2)
    expect(publishedConfig.modelConfig.agentConfig.tools[0]).toEqual(
      expect.objectContaining({
        isDeleted: true,
        notAuthor: true,
        tool_name: 'search',
        tool_parameters: {},
      }),
    )
  })

  it('should normalize an empty chat prompt config for completion apps', () => {
    const publishedConfig = buildPublishedConfig({
      backendModelConfig: createAppModelConfigFixture({
        chat_prompt_config: {},
        completion_prompt_config: {
          prompt: { text: 'completion' },
          conversation_histories_role: {
            assistant_prefix: '',
            user_prefix: '',
          },
        },
        dataset_configs: {
          retrieval_model: 'multiple',
          datasets: { datasets: [] },
        },
        external_data_tools: [],
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o',
          mode: ModelModeType.completion,
          completion_params: {},
        },
        user_input_form: [],
      }),
      collectionList: [],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        retrieval_model: RETRIEVE_TYPE.multiWay,
      }),
      mode: 'completion' as const,
      nextDataSets: [],
    })

    expect(publishedConfig.chatPromptConfig).toEqual(DEFAULT_CHAT_PROMPT_CONFIG)
    expect(publishedConfig.modelConfig.chat_prompt_config).toEqual(DEFAULT_CHAT_PROMPT_CONFIG)
  })

  it('should normalize an empty completion prompt config for chat apps', () => {
    const publishedConfig = buildPublishedConfig({
      backendModelConfig: createAppModelConfigFixture({
        chat_prompt_config: {
          prompt: [{ role: 'system', text: 'chat' }],
        },
        completion_prompt_config: {},
        dataset_configs: {
          retrieval_model: 'multiple',
          datasets: { datasets: [] },
        },
        external_data_tools: [],
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o',
          mode: ModelModeType.chat,
          completion_params: {},
        },
        user_input_form: [],
      }),
      collectionList: [],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        retrieval_model: RETRIEVE_TYPE.multiWay,
      }),
      mode: 'chat',
      nextDataSets: [],
    })

    expect(publishedConfig.completionPromptConfig).toEqual(DEFAULT_COMPLETION_PROMPT_CONFIG)
    expect(publishedConfig.modelConfig.completion_prompt_config).toEqual(
      DEFAULT_COMPLETION_PROMPT_CONFIG,
    )
  })

  it('preserves a configured reranking model over the currently available default', () => {
    const datasetConfigs = buildConfigurationDatasetConfigs({
      backendModelConfig: createAppModelConfigFixture({
        dataset_configs: {
          retrieval_model: 'multiple',
          datasets: { datasets: [] },
          reranking_model: {
            reranking_model_name: 'rerank-1',
            reranking_provider_name: 'langgenius/cohere/cohere',
          },
        },
      }),
      currentRerankModel: 'default-reranker',
      currentRerankProvider: 'langgenius/cohere/cohere',
      nextDataSets: [],
    })

    expect(datasetConfigs.retrieval_model).toBe(RETRIEVE_TYPE.multiWay)
    expect(datasetConfigs.reranking_model).toEqual(
      expect.objectContaining({
        reranking_model_name: 'rerank-1',
        reranking_provider_name: 'langgenius/cohere/cohere',
      }),
    )
  })

  it('should build a publish body for advanced prompts and dataset selections', () => {
    const body = buildPublishBody({
      chatPromptConfig: { prompt: [{ role: 'system', text: 'hi' }] },
      completionParams: { temperature: 0.7 },
      completionPromptConfig: {
        prompt: { text: 'completion' },
        conversation_histories_role: {
          assistant_prefix: 'assistant',
          user_prefix: 'user',
        },
      },
      contextVar: 'context',
      dataSets: [createDatasetFixture({ id: 'dataset-1' })],
      datasetConfigs: createDatasetConfigsFixture({
        retrieval_model: RETRIEVE_TYPE.multiWay,
        datasets: { datasets: [] },
      }),
      externalDataToolsConfig: [],
      features: {
        moreLikeThis: { enabled: true },
        opening: {
          enabled: true,
          opening_statement: 'hello',
          suggested_questions: ['how are you?'],
        },
        moderation: { enabled: false },
        speech2text: { enabled: false },
        text2speech: { enabled: false, voice: '', language: '' },
        file: {
          enabled: true,
          fileUploadConfig: createFileUploadConfigFixture(),
          image: {
            enabled: true,
            detail: 'high',
            number_limits: 2,
            transfer_methods: ['local_file'],
          },
        },
        suggested: { enabled: false },
        citation: { enabled: true },
      },
      isAdvancedMode: true,
      isFunctionCall: true,
      modelConfig: createModelConfigFixture({
        agentConfig: {
          enabled: true,
          max_iteration: 3,
          strategy: AgentStrategy.react,
          tools: [],
        },
      }),
      modelId: 'gpt-4o',
      modelProvider: 'langgenius/openai/openai',
      promptMode: 'advanced',
      promptTemplate: 'hello {{name}}',
      promptVariables: [{ key: 'name', name: 'Name', required: true, type: 'string' }],
      resolvedModelModeType: ModelModeType.chat,
    })

    expect(body).toEqual(
      expect.objectContaining({
        chat_prompt_config: { prompt: [{ role: 'system', text: 'hi' }] },
        dataset_query_variable: 'context',
        opening_statement: 'hello',
        pre_prompt: '',
        prompt_type: 'advanced',
        suggested_questions: ['how are you?'],
      }),
    )
    expect(body.agent_mode?.strategy).toBe(AgentStrategy.functionCall)
    expect(body.dataset_configs?.datasets?.datasets).toEqual([
      { dataset: { enabled: true, id: 'dataset-1' } },
    ])
    expect(body.model).toEqual(
      expect.objectContaining({
        completion_params: { temperature: 0.7 },
        mode: ModelModeType.chat,
        name: 'gpt-4o',
        provider: 'langgenius/openai/openai',
      }),
    )
  })

  it('should load and normalize the initial configuration state', async () => {
    mockFetchCollectionList.mockResolvedValue([
      createToolProviderFixture({ id: 'tool-1', icon: '/tool.svg' }),
    ])
    mockFetchAppDetailDirect.mockResolvedValue({
      deleted_tools: [],
      mode: 'chat',
      model_config: createAppModelConfigFixture({
        prompt_type: 'advanced',
        chat_prompt_config: {
          prompt: [{ role: 'system', text: 'hi' }],
        },
        completion_prompt_config: {
          prompt: { text: 'completion' },
          conversation_histories_role: {
            assistant_prefix: 'assistant',
            user_prefix: 'user',
          },
        },
        dataset_configs: {
          retrieval_model: 'multiple',
          datasets: {
            datasets: [{ dataset: { id: 'dataset-1', enabled: true } }],
          },
        },
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o',
          mode: ModelModeType.chat,
          completion_params: { temperature: 0.7 },
        },
        opening_statement: 'hello',
        suggested_questions: ['how are you?'],
        more_like_this: { enabled: true },
        speech_to_text: { enabled: false },
        text_to_speech: { enabled: false, voice: '', language: '' },
        retriever_resource: { enabled: true },
        annotation_reply: {
          enabled: true,
          id: 'annotation-1',
          score_threshold: 0.9,
          embedding_model: {
            embedding_provider_name: 'langgenius/openai/openai',
            embedding_model_name: 'text-embedding-3-small',
          },
        },
        sensitive_word_avoidance: { enabled: false },
        external_data_tools: [],
        user_input_form: [],
        pre_prompt: '',
      }),
    })
    mockFetchDatasets.mockResolvedValue({
      data: [createDatasetFixture({ id: 'dataset-1', name: 'Dataset One' })],
    })

    const state = await loadConfigurationState({
      appId: 'app-1',
      basePath: '/console',
    })

    expect(mockFetchCollectionList).toHaveBeenCalledTimes(1)
    expect(mockFetchAppDetailDirect).toHaveBeenCalledWith({ params: { app_id: 'app-1' } })
    expect(mockFetchDatasets).toHaveBeenCalledWith({
      query: {
        ids: ['dataset-1'],
        page: 1,
      },
    })
    expect(state.collectionList[0]!.icon).toBe('/console/tool.svg')
    expect(state.promptMode).toBe('advanced')
    expect(state.nextDataSets).toEqual([
      createDatasetFixture({ id: 'dataset-1', name: 'Dataset One' }),
    ])
    expect(state.annotationConfig).toEqual(
      expect.objectContaining({
        enabled: true,
        embedding_model: expect.objectContaining({
          embedding_provider_name: 'langgenius/openai/openai',
        }),
      }),
    )
    expect(state.publishedConfig.modelConfig.model_id).toBe('gpt-4o')
  })

  it('should load dataset tools from agent mode and keep disabled annotation config unchanged', async () => {
    mockFetchCollectionList.mockResolvedValue([])
    mockFetchDatasets.mockResolvedValue({
      data: [createDatasetFixture({ id: 'dataset-from-tool', name: 'Dataset From Tool' })],
    })
    mockFetchAppDetailDirect.mockResolvedValue({
      deleted_tools: [],
      mode: 'agent-chat' as const,
      model_config: createAppModelConfigFixture({
        prompt_type: 'simple',
        chat_prompt_config: { prompt: [] },
        completion_prompt_config: undefined,
        dataset_configs: {
          retrieval_model: 'multiple',
          datasets: { datasets: [] },
        },
        agent_mode: {
          enabled: false,
          tools: [
            {
              dataset: {
                enabled: true,
                id: 'dataset-from-tool',
              },
            },
          ],
        },
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o',
          mode: ModelModeType.chat,
          completion_params: {},
        },
        annotation_reply: { enabled: false },
        more_like_this: undefined,
        speech_to_text: undefined,
        text_to_speech: undefined,
        retriever_resource: undefined,
        suggested_questions: undefined,
        suggested_questions_after_answer: undefined,
        external_data_tools: [],
        user_input_form: [],
        pre_prompt: '',
      }),
    })

    const state = await loadConfigurationState({ appId: 'app-2' })

    expect(mockFetchDatasets).toHaveBeenCalledWith({
      query: {
        page: 1,
        ids: ['dataset-from-tool'],
      },
    })
    expect(state.nextDataSets).toEqual([
      createDatasetFixture({ id: 'dataset-from-tool', name: 'Dataset From Tool' }),
    ])
    expect(state.annotationConfig).toEqual(
      expect.objectContaining({
        enabled: false,
      }),
    )
  })

  it('should initialize the disabled annotation draft from the response', async () => {
    mockFetchCollectionList.mockResolvedValue([])
    mockFetchAppDetailDirect.mockResolvedValue({
      deleted_tools: [],
      mode: 'chat',
      model_config: createAppModelConfigFixture({
        prompt_type: 'simple',
        chat_prompt_config: { prompt: [] },
        completion_prompt_config: undefined,
        dataset_configs: {
          retrieval_model: 'multiple',
          datasets: { datasets: [] },
        },
        model: {
          provider: 'langgenius/openai/openai',
          name: 'gpt-4o',
          mode: ModelModeType.chat,
          completion_params: {},
        },
        more_like_this: undefined,
        speech_to_text: undefined,
        text_to_speech: undefined,
        retriever_resource: undefined,
        suggested_questions: undefined,
        suggested_questions_after_answer: undefined,
        external_data_tools: [],
        user_input_form: [],
        pre_prompt: '',
      }),
    })

    const state = await loadConfigurationState({ appId: 'app-3' })

    expect(state.annotationConfig).toEqual(expect.objectContaining({ enabled: false, id: '' }))
  })

  it('updates selected datasets and preserves retrieval settings', () => {
    const setDataSets = vi.fn()
    const setDatasetConfigs = vi.fn()
    const setRerankSettingModalOpen = vi.fn()
    const hideSelectDataSet = vi.fn()
    const formattingChangedDispatcher = vi.fn()

    const handleSelect = createDatasetSelectHandler({
      currentRerankModel: 'rerank-1',
      currentRerankProvider: 'langgenius/cohere/cohere',
      dataSets: [createDatasetFixture({ id: 'dataset-1', name: 'Dataset One' })],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        reranking_enable: false,
        reranking_model: {
          reranking_model_name: '',
          reranking_provider_name: '',
        },
        retrieval_model: RETRIEVE_TYPE.multiWay,
        score_threshold: 0.5,
        score_threshold_enabled: false,
        top_k: 3,
      }),
      datasetConfigsRef: {
        current: createDatasetConfigsFixture({
          datasets: { datasets: [] },
          reranking_model: {
            reranking_model_name: '',
            reranking_provider_name: '',
          },
          retrieval_model: RETRIEVE_TYPE.multiWay,
          score_threshold_enabled: false,
        }),
      },
      formattingChangedDispatcher,
      hideSelectDataSet,
      setDataSets,
      setDatasetConfigs,
      setRerankSettingModalOpen,
    })

    handleSelect([createDatasetFixture({ id: 'dataset-2' })])

    expect(formattingChangedDispatcher).toHaveBeenCalledTimes(1)
    expect(setDataSets).toHaveBeenCalledWith([createDatasetFixture({ id: 'dataset-2' })])
    expect(hideSelectDataSet).toHaveBeenCalledTimes(1)
    expect(setDatasetConfigs).toHaveBeenCalledWith(
      expect.objectContaining({
        retrieval_model: RETRIEVE_TYPE.multiWay,
        score_threshold_enabled: false,
      }),
    )
    expect(setRerankSettingModalOpen).not.toHaveBeenCalled()
  })

  it('should reuse the current dataset metadata when a renamed selection omits names', () => {
    const setDataSets = vi.fn()
    const setDatasetConfigs = vi.fn()

    const handleSelect = createDatasetSelectHandler({
      currentRerankModel: 'rerank-1',
      currentRerankProvider: 'langgenius/cohere/cohere',
      dataSets: [createDatasetFixture({ id: 'dataset-1', name: 'Dataset One' })],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        retrieval_model: RETRIEVE_TYPE.multiWay,
        score_threshold_enabled: false,
      }),
      datasetConfigsRef: {
        current: createDatasetConfigsFixture({
          datasets: { datasets: [] },
          retrieval_model: RETRIEVE_TYPE.multiWay,
          score_threshold_enabled: false,
        }),
      },
      formattingChangedDispatcher: vi.fn(),
      hideSelectDataSet: vi.fn(),
      setDataSets,
      setDatasetConfigs,
      setRerankSettingModalOpen: vi.fn(),
    })

    handleSelect([
      createDatasetFixture({ id: 'dataset-1', name: '' }),
      createDatasetFixture({ id: 'dataset-2', name: 'Dataset Two' }),
    ])

    expect(setDataSets).toHaveBeenCalledWith([
      createDatasetFixture({ id: 'dataset-1', name: 'Dataset One' }),
      createDatasetFixture({ id: 'dataset-2', name: 'Dataset Two' }),
    ])
  })

  it('should only hide the selector when dataset selections do not change', () => {
    const formattingChangedDispatcher = vi.fn()
    const hideSelectDataSet = vi.fn()
    const setDataSets = vi.fn()
    const setDatasetConfigs = vi.fn()
    const handleSelect = createDatasetSelectHandler({
      currentRerankModel: 'rerank-1',
      currentRerankProvider: 'langgenius/cohere/cohere',
      dataSets: [createDatasetFixture({ id: 'dataset-1', name: 'Dataset One' })],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        retrieval_model: RETRIEVE_TYPE.multiWay,
        score_threshold_enabled: false,
      }),
      datasetConfigsRef: { current: createDatasetConfigsFixture({}) },
      formattingChangedDispatcher,
      hideSelectDataSet,
      setDataSets,
      setDatasetConfigs,
      setRerankSettingModalOpen: vi.fn(),
    })

    handleSelect([createDatasetFixture({ id: 'dataset-1', name: 'Dataset One' })])

    expect(hideSelectDataSet).toHaveBeenCalledTimes(1)
    expect(formattingChangedDispatcher).not.toHaveBeenCalled()
    expect(setDataSets).not.toHaveBeenCalled()
    expect(setDatasetConfigs).not.toHaveBeenCalled()
  })

  it('should keep named datasets and open rerank settings when the selection mode requires it', () => {
    const setDataSets = vi.fn()
    const setRerankSettingModalOpen = vi.fn()
    const nextDataSets = [
      createDatasetFixture({ id: 'dataset-2', name: 'Dataset Two', provider: 'external' }),
    ]

    const handleSelect = createDatasetSelectHandler({
      currentRerankModel: 'rerank-1',
      currentRerankProvider: 'langgenius/cohere/cohere',
      dataSets: [],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        retrieval_model: RETRIEVE_TYPE.multiWay,
        score_threshold_enabled: false,
      }),
      datasetConfigsRef: {
        current: createDatasetConfigsFixture({
          datasets: { datasets: [] },
          retrieval_model: RETRIEVE_TYPE.multiWay,
          score_threshold_enabled: false,
        }),
      },
      formattingChangedDispatcher: vi.fn(),
      hideSelectDataSet: vi.fn(),
      setDataSets,
      setDatasetConfigs: vi.fn(),
      setRerankSettingModalOpen,
    })

    handleSelect(nextDataSets)

    expect(setDataSets).toHaveBeenCalledWith(nextDataSets)
    expect(setRerankSettingModalOpen).toHaveBeenCalledWith(true)
  })

  it.each(['chat prompt', 'model parameters'])(
    'reports invalid %s without publishing or replacing the saved configuration',
    async (invalidField) => {
      const backendModelConfig = createAppModelConfigFixture({
        model: { provider: 'openai', name: 'gpt-4o', mode: 'chat', completion_params: {} },
      })
      const config = buildPublishedConfig({
        backendModelConfig,
        collectionList: [],
        datasetConfigs: buildConfigurationDatasetConfigs({ backendModelConfig, nextDataSets: [] }),
        mode: 'chat',
        nextDataSets: [],
      })
      const setPublishedConfig = vi.fn()
      const updateModelConfig = vi.fn()
      const onPublish = createPublishHandler({
        appId: 'app-1',
        chatPromptConfig:
          invalidField === 'chat prompt'
            ? { prompt: [{ text: 'Missing role' }] }
            : config.chatPromptConfig,
        completionParamsState:
          invalidField === 'model parameters'
            ? { temperature: Number.NaN }
            : config.completionParams,
        completionPromptConfig: config.completionPromptConfig,
        contextVarEmpty: false,
        dataSets: [],
        datasetConfigs: config.datasetConfigs,
        externalDataToolsConfig: [],
        hasSetBlockStatus: { history: true, query: true },
        isAdvancedMode: true,
        isFunctionCall: false,
        mode: 'chat',
        modelConfig: config.modelConfig,
        promptEmpty: false,
        promptMode: 'advanced',
        resolvedModelModeType: ModelModeType.chat,
        setCanReturnToSimpleMode: vi.fn(),
        setPublishedConfig,
        t,
      })

      await expect(onPublish(updateModelConfig)).rejects.toThrow()
      expect(mockToastError).toHaveBeenCalledWith('api.actionFailed')
      expect(updateModelConfig).not.toHaveBeenCalled()
      expect(setPublishedConfig).not.toHaveBeenCalled()
      expect(mockToastSuccess).not.toHaveBeenCalled()
    },
  )

  it('should validate and publish configuration changes', async () => {
    const setPublishedConfig = vi.fn()
    const setCanReturnToSimpleMode = vi.fn()
    const mockUpdateAppModelConfig = vi.fn().mockResolvedValue(undefined)

    const onPublish = createPublishHandler({
      appId: 'app-1',
      chatPromptConfig: { prompt: [{ role: 'system', text: 'hi' }] },
      completionParamsState: { temperature: 0.7 },
      completionPromptConfig: {
        prompt: { text: 'completion' },
        conversation_histories_role: {
          assistant_prefix: 'assistant',
          user_prefix: 'user',
        },
      },
      contextVar: 'context',
      contextVarEmpty: false,
      dataSets: [createDatasetFixture({ id: 'dataset-1' })],
      datasetConfigs: createDatasetConfigsFixture({
        datasets: { datasets: [] },
        retrieval_model: RETRIEVE_TYPE.multiWay,
        top_k: 7,
      }),
      externalDataToolsConfig: [{ enabled: true, variable: 'external' }],
      hasSetBlockStatus: {
        history: true,
        query: true,
      },
      isAdvancedMode: true,
      isFunctionCall: true,
      mode: 'chat',
      modelConfig: createModelConfigFixture({
        agentConfig: {
          enabled: true,
          max_iteration: 3,
          strategy: AgentStrategy.react,
          tools: [],
        },
        configs: {
          prompt_template: 'hello {{name}}',
          prompt_variables: [{ key: 'name', name: 'Name', required: true, type: 'string' }],
        },
        model_id: 'gpt-4o',
        provider: 'langgenius/openai/openai',
      }),
      promptEmpty: false,
      promptMode: 'advanced',
      resolvedModelModeType: ModelModeType.chat,
      setCanReturnToSimpleMode,
      setPublishedConfig,
      t,
    })

    const result = await onPublish(
      mockUpdateAppModelConfig,
      {
        model: 'published-model',
        provider: 'published-provider',
        parameters: { temperature: 0.2 },
      },
      {
        moreLikeThis: { enabled: true },
        opening: { enabled: false, opening_statement: '', suggested_questions: [] },
        moderation: { enabled: true },
        speech2text: { enabled: false },
        text2speech: { enabled: false, voice: '', language: '' },
        file: {
          enabled: false,
          image: {
            enabled: false,
            detail: 'low',
            number_limits: 1,
            transfer_methods: ['local_file'],
          },
        },
        suggested: { enabled: false },
        citation: { enabled: true },
      },
    )

    expect(result).toBe(true)
    expect(mockUpdateAppModelConfig).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_mode: expect.objectContaining({
            strategy: AgentStrategy.functionCall,
          }),
        }),
        params: { app_id: 'app-1' },
      }),
    )
    expect(setPublishedConfig).toHaveBeenCalledWith(
      expect.objectContaining({
        chatPromptConfig: { prompt: [{ role: 'system', text: 'hi' }] },
        completionParams: { temperature: 0.2 },
        datasetConfigs: expect.objectContaining({ top_k: 7 }),
        externalDataToolsConfig: [{ enabled: true, variable: 'external' }],
        modelConfig: expect.objectContaining({
          file_upload: expect.objectContaining({
            image: expect.objectContaining({ detail: 'low' }),
          }),
          model_id: 'published-model',
          opening_statement: '',
          provider: 'published-provider',
          sensitive_word_avoidance: { enabled: true },
        }),
        promptMode: 'advanced',
      }),
    )
    expect(mockToastSuccess).toHaveBeenCalledWith('api.success')
    expect(setCanReturnToSimpleMode).toHaveBeenCalledWith(false)
  })

  it('should block publish when required prompt sections are missing', async () => {
    const mockUpdateAppModelConfig = vi.fn()
    const createBasePublishHandler = (overrides: Record<string, unknown>) =>
      createPublishHandler({
        appId: 'app-1',
        chatPromptConfig: { prompt: [{ role: 'system', text: 'hi' }] },
        completionParamsState: { temperature: 0.7 },
        completionPromptConfig: {
          prompt: { text: 'completion' },
          conversation_histories_role: {
            assistant_prefix: 'assistant',
            user_prefix: 'user',
          },
        },
        contextVar: 'context',
        contextVarEmpty: false,
        dataSets: [],
        datasetConfigs: createDatasetConfigsFixture({ datasets: { datasets: [] } }),
        externalDataToolsConfig: [],
        hasSetBlockStatus: {
          history: true,
          query: true,
        },
        isAdvancedMode: true,
        isFunctionCall: false,
        mode: 'chat',
        modelConfig: createModelConfigFixture({
          configs: {
            prompt_template: 'hello',
            prompt_variables: [],
          },
          model_id: 'gpt-4o',
          provider: 'langgenius/openai/openai',
        }),
        promptEmpty: false,
        promptMode: 'advanced',
        resolvedModelModeType: ModelModeType.completion,
        setCanReturnToSimpleMode: vi.fn(),
        setPublishedConfig: vi.fn(),
        t,
        ...overrides,
      })

    await createBasePublishHandler({ promptEmpty: true })(mockUpdateAppModelConfig)
    await createBasePublishHandler({ hasSetBlockStatus: { history: false, query: true } })(
      mockUpdateAppModelConfig,
    )
    await createBasePublishHandler({ hasSetBlockStatus: { history: true, query: false } })(
      mockUpdateAppModelConfig,
    )
    await createBasePublishHandler({ contextVarEmpty: true })(mockUpdateAppModelConfig)

    expect(mockToastError).toHaveBeenNthCalledWith(1, 'otherError.promptNoBeEmpty')
    expect(mockToastError).toHaveBeenNthCalledWith(2, 'otherError.historyNoBeEmpty')
    expect(mockToastError).toHaveBeenNthCalledWith(3, 'otherError.queryNoBeEmpty')
    expect(mockToastError).toHaveBeenNthCalledWith(
      4,
      'feature.dataSet.queryVariable.contextVarNotEmpty',
    )
    expect(mockUpdateAppModelConfig).not.toHaveBeenCalled()
  })

  it('should migrate prompts, update vision support, and merge completion params on model change', async () => {
    const handleSetVisionConfig = vi.fn()
    const migrateToDefaultPrompt = vi.fn()
    const setCompletionParams = vi.fn()
    const setModelConfig = vi.fn()

    mockFetchAndMergeValidCompletionParams.mockResolvedValue({
      params: { temperature: 0.3 },
      removedDetails: {},
    })

    const onModelChange = createModelChangeHandler({
      chatPromptLength: 0,
      completionParamsState: { temperature: 0.7 },
      completionPromptConfig: {
        prompt: { text: '' },
        conversation_histories_role: {
          assistant_prefix: '',
          user_prefix: '',
        },
      },
      handleSetVisionConfig,
      isAdvancedMode: true,
      migrateToDefaultPrompt,
      mode: 'chat',
      modelConfig: createModelConfigFixture({
        model_id: 'gpt-4o-mini',
        provider: 'langgenius/openai/openai',
      }),
      resolvedModelModeType: ModelModeType.chat,
      setCompletionParams,
      setModelConfig,
      t,
      visionConfig: baseVisionConfig,
    })

    await onModelChange({
      features: ['vision'],
      mode: ModelModeType.completion,
      modelId: 'gpt-4o',
      provider: 'langgenius/openai/openai',
    })

    expect(migrateToDefaultPrompt).toHaveBeenCalledWith(true, ModelModeType.completion)
    expect(setModelConfig).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        provider: 'langgenius/openai/openai',
        model_id: 'gpt-4o',
        mode: ModelModeType.completion,
      }),
    )
    expect(handleSetVisionConfig).toHaveBeenCalledWith(
      {
        ...baseVisionConfig,
        enabled: true,
      },
      true,
    )
    expect(setCompletionParams).toHaveBeenCalledWith({ temperature: 0.3 })
  })

  it('should warn when parameters are removed and reset params on fetch failure', async () => {
    const handleSetVisionConfig = vi.fn()
    const migrateToDefaultPrompt = vi.fn()
    const setCompletionParams = vi.fn()
    const setModelConfig = vi.fn()
    const translate = withSelectorKey((key: string, options?: { parameters?: string }) =>
      options?.parameters ? `${key}: ${options.parameters}` : key,
    ) as typeof t

    mockFetchAndMergeValidCompletionParams
      .mockResolvedValueOnce({
        params: { temperature: 0.3 },
        removedDetails: { top_k: 'unsupported', max_tokens: 'out of range (1-512)' },
      })
      .mockRejectedValueOnce(new Error('boom'))

    const onModelChange = createModelChangeHandler({
      chatPromptLength: 0,
      completionParamsState: { temperature: 0.7, top_k: 10, max_tokens: 1024 },
      completionPromptConfig: {
        prompt: { text: '' },
        conversation_histories_role: {
          assistant_prefix: 'assistant',
          user_prefix: 'user',
        },
      },
      handleSetVisionConfig,
      isAdvancedMode: true,
      migrateToDefaultPrompt,
      mode: 'completion' as const,
      modelConfig: createModelConfigFixture({
        model_id: 'gpt-4o-mini',
        provider: 'langgenius/openai/openai',
      }),
      resolvedModelModeType: ModelModeType.chat,
      setCompletionParams,
      setModelConfig,
      t: translate,
      visionConfig: baseVisionConfig,
    })

    await onModelChange({
      features: [],
      mode: ModelModeType.completion,
      modelId: 'gpt-4o',
      provider: 'langgenius/openai/openai',
    })
    await onModelChange({
      features: [],
      mode: ModelModeType.chat,
      modelId: 'gpt-4.1',
      provider: 'langgenius/openai/openai',
    })

    expect(migrateToDefaultPrompt).toHaveBeenCalledWith(true, ModelModeType.completion)
    expect(migrateToDefaultPrompt).toHaveBeenCalledWith(true, ModelModeType.chat)
    expect(mockToastWarning).toHaveBeenCalledExactlyOnceWith(
      'modelProvider.parametersInvalidRemoved: top_k, max_tokens (out of range (1-512))',
    )
    expect(mockToastError).toHaveBeenCalledExactlyOnceWith('boom')
    expect(setCompletionParams).toHaveBeenCalledWith({})
  })
})
