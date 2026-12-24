import type { PropsWithChildren } from 'react'
import type { AgentConfigurePublishResult } from '../use-agent-configure-sync'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { zToolProviderListResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createStore, Provider as JotaiProvider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { Suspense } from 'react'
import { CollectionType } from '@/app/components/tools/types'
import { MetadataFilteringModeEnum } from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { AgentPermission } from '@/features/agent-v2/acl'
import { defaultAgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import {
  agentComposerDraftAtom,
  agentComposerSavedDraftAtom,
} from '@/features/agent-v2/agent-composer/store'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import { consoleQuery } from '@/service/console'
import { createHttpError, httpErrorFromResponse } from '@/service/http-error'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createDeferred as createDeferredPromise } from '@/test/deferred'
import { createAgentFixture } from '@/test/fixtures/agent'
import { useAgentConfigureSync } from '../use-agent-configure-sync'

const toastMock = vi.hoisted(() => ({
  error: vi.fn(),
  success: vi.fn(),
}))

const trackEventMock = vi.hoisted(() => vi.fn())

const validateToolConfig = vi.hoisted(() => vi.fn())
const toolProviderState = vi.hoisted(() => ({
  builtInTools: [] as ToolWithProvider[] | undefined,
  customTools: [] as ToolWithProvider[] | undefined,
  mcpTools: [] as ToolWithProvider[] | undefined,
  workflowTools: [] as ToolWithProvider[] | undefined,
}))

const marketplacePluginState = vi.hoisted(() => ({
  label: undefined as Record<string, string> | undefined,
}))

const composerPutMutationFn = vi.hoisted(() =>
  vi.fn(
    async (variables: {
      body: {
        agent_soul: Record<string, unknown>
      }
    }) => ({
      agent_soul: variables.body.agent_soul,
    }),
  ),
)

const flushSharedDraft = vi.hoisted(() => vi.fn<() => Promise<void>>())

const composerPutRequestContexts = vi.hoisted(
  () => [] as Array<{ keepalive?: boolean; silent?: boolean } | undefined>,
)

const composerPutMutationOptions = vi.hoisted(() =>
  vi.fn(
    (options?: {
      context?: {
        keepalive?: boolean
        silent?: boolean
      }
      onSuccess?: (
        data: { agent_soul: Record<string, unknown> },
        variables: {
          params: { agent_id: string }
          body: {
            agent_soul: Record<string, unknown>
          }
        },
      ) => void
    }) => ({
      ...options,
      mutationFn: async (variables: {
        params: { agent_id: string }
        body: {
          agent_soul: Record<string, unknown>
        }
      }) => {
        composerPutRequestContexts.push(options?.context)
        return composerPutMutationFn(variables)
      },
    }),
  ),
)

type PublishAgentVariables = {
  params: { agent_id: string }
  body: Record<string, never>
}

type PublishAgentResponse = {
  publication_kind: 'first' | 'update'
  active_config_snapshot: Record<string, unknown> | null
  active_config_snapshot_id: string
  result: string
}

const publishAgentMutationFn = vi.hoisted(() =>
  vi.fn(async (_variables: PublishAgentVariables): Promise<PublishAgentResponse> => ({
    active_config_snapshot: {
      id: 'snapshot-1',
    },
    active_config_snapshot_id: 'snapshot-1',
    result: 'success',
    publication_kind: 'update',
  })),
)

const publishAgentMutationOptions = vi.hoisted(() =>
  vi.fn(
    (options?: {
      context?: {
        silent?: boolean
      }
      onSuccess?: (data: PublishAgentResponse, variables: PublishAgentVariables) => void
    }) => ({
      ...options,
      mutationFn: async (variables: PublishAgentVariables) => {
        return publishAgentMutationFn(variables)
      },
    }),
  ),
)

const configuredModel = {
  provider: 'langgenius/openai/openai',
  model: 'gpt-4o-mini',
}

vi.mock('@/app/notifications', () => ({
  toast: toastMock,
}))

vi.mock('@/app/components/base/amplitude/utils', () => ({
  trackEvent: trackEventMock,
}))

vi.mock('@/context/i18n', () => ({
  useGetLanguage: () => 'en_US',
}))

vi.mock('@/service/marketplace', async (importOriginal) => {
  const { withMarketplaceResponses } = await import('@/test/marketplace-service')
  return withMarketplaceResponses(await importOriginal(), {
    pluginsByVersions: async ({ body }) => ({
      data: {
        list: marketplacePluginState.label
          ? body.plugin_tuples.map(({ org, name }) => ({
              plugin: {
                label: marketplacePluginState.label,
                labels: marketplacePluginState.label,
                name,
                plugin_id: `${org}/${name}`,
              },
            }))
          : [],
      },
    }),
  })
})

vi.mock('@/service/console', async () => {
  const { consoleOperationStub } = await import('@/test/console/operation-hooks')
  return {
    consoleClient: {
      agent: { byAgentId: { composer: { validate: { post: validateToolConfig } } } },
    },
    consoleQuery: {
      systemFeatures: {
        get: consoleOperationStub('systemFeatures.get'),
      },
      workspaces: {
        current: {
          tools: {
            builtin: { get: consoleOperationStub('workspaces.current.tools.builtin.get') },
            api: { get: consoleOperationStub('workspaces.current.tools.api.get') },
            workflow: { get: consoleOperationStub('workspaces.current.tools.workflow.get') },
            mcp: { get: consoleOperationStub('workspaces.current.tools.mcp.get') },
          },
        },
      },
      agent: {
        get: consoleOperationStub('agent.get'),
        byAgentId: {
          get: consoleOperationStub('agent.byAgentId.get'),
          apiAccess: {
            get: consoleOperationStub('agent.byAgentId.apiAccess.get'),
          },
          composer: {
            get: consoleOperationStub('agent.byAgentId.composer.get'),
            put: {
              mutationOptions: composerPutMutationOptions,
            },
          },
          publish: {
            post: {
              mutationOptions: publishAgentMutationOptions,
            },
          },
          versions: {
            get: consoleOperationStub('agent.byAgentId.versions.get'),
          },
        },
      },
    },
  }
})

function renderUseAgentConfigureSync({
  agentName = 'Agent',
  baseConfig,
  currentModel,
  enabled = true,
  publishEnabled,
}: {
  agentName?: Parameters<typeof useAgentConfigureSync>[0]['agentName']
  baseConfig?: Parameters<typeof useAgentConfigureSync>[0]['baseConfig']
  currentModel?: AgentSoulConfigFormState['model']
  enabled?: boolean
  publishEnabled?: boolean
} = {}) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  queryClient.setQueryData(
    consoleQuery.systemFeatures.get.queryKey(),
    createSystemFeaturesFixture(),
  )
  queryClient.setQueryData(
    consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
    createAgentFixture(),
  )
  const tools = consoleQuery.workspaces.current.tools
  for (const [operation, data] of [
    [tools.builtin.get, toolProviderState.builtInTools],
    [tools.api.get, toolProviderState.customTools],
    [tools.mcp.get, toolProviderState.mcpTools],
    [tools.workflow.get, toolProviderState.workflowTools],
  ] as const) {
    queryClient.setQueryDefaults(operation.key(), { staleTime: Infinity })
    if (data) queryClient.setQueryData(operation.queryKey(), zToolProviderListResponse.parse(data))
  }
  const store = createStore()
  store.set(queryClientAtom, queryClient)
  const initialDraft = currentModel
    ? { ...defaultAgentSoulConfigFormState, model: currentModel }
    : defaultAgentSoulConfigFormState
  store.set(agentComposerDraftAtom, initialDraft)
  store.set(agentComposerSavedDraftAtom, initialDraft)
  const wrapper = ({ children }: PropsWithChildren) => (
    <QueryClientProvider client={queryClient}>
      <JotaiProvider store={store}>
        <Suspense fallback={null}>{children}</Suspense>
      </JotaiProvider>
    </QueryClientProvider>
  )

  return {
    ...renderHook(
      (props) => {
        return useAgentConfigureSync({
          agentId: 'agent-1',
          agentName: props.agentName,
          baseConfig: props.baseConfig,
          enabled: props.enabled,
          publishEnabled: publishEnabled ?? props.enabled,
          collaboration: {
            status: 'ready',
            users: [],
            pending: false,
            enabled: props.enabled,
            currentUserId: 'user-1',
            flush: props.enabled ? flushSharedDraft : async () => {},
            reconnect: () => {},
            setPresence: () => {},
            applyPrompt: () => {},
          },
        })
      },
      {
        initialProps: {
          agentName,
          baseConfig,
          currentModel,
          enabled,
        },
        wrapper,
      },
    ),
    queryClient,
    store,
  }
}

const credentialRequiredProvider = {
  id: 'google',
  name: 'google',
  author: 'Google',
  description: {
    en_US: 'Google tools.',
    zh_Hans: 'Google 工具。',
  },
  icon: 'https://example.com/google.svg',
  icon_dark: 'https://example.com/google-dark.svg',
  label: {
    en_US: 'Google Tools',
    zh_Hans: 'Google 工具',
  },
  type: CollectionType.builtIn,
  team_credentials: {
    api_key: {
      label: {
        en_US: 'API Key',
        zh_Hans: 'API Key',
      },
      placeholder: {
        en_US: 'Enter API key',
        zh_Hans: '输入 API Key',
      },
      required: true,
      type: 'secret-input',
      variable: 'api_key',
    },
  },
  is_team_authorization: false,
  allow_delete: false,
  labels: [],
  meta: {
    version: '0.0.1',
  },
  tools: [],
} satisfies ToolWithProvider

describe('useAgentConfigureSync', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    flushSharedDraft.mockReset().mockResolvedValue(undefined)
    toolProviderState.builtInTools = []
    toolProviderState.customTools = []
    toolProviderState.mcpTools = []
    toolProviderState.workflowTools = []
    marketplacePluginState.label = undefined
  })

  it('waits for acknowledged shared edits before explicit publication and never sends a full draft', async () => {
    const ack = createDeferredPromise<void>()
    flushSharedDraft.mockReturnValueOnce(ack.promise)
    const { result } = renderUseAgentConfigureSync({ currentModel: configuredModel })
    let publishing!: Promise<AgentConfigurePublishResult | false>
    act(() => {
      publishing = result.current.publishDraft()
    })
    await act(async () => {
      await Promise.resolve()
    })
    expect(flushSharedDraft).toHaveBeenCalledOnce()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    await act(async () => {
      ack.resolve()
      await publishing
    })
    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).toHaveBeenCalledWith({
      params: { agent_id: 'agent-1' },
      body: {},
    })
    expect(trackEventMock).toHaveBeenCalledWith(
      'app_published_time',
      expect.objectContaining({ app_id: 'agent-1' }),
    )
  })

  it('flushes on explicit save and leaves automatic edits and teardown to collaboration', async () => {
    const { result, store, unmount } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })
    act(() => {
      store.set(agentComposerPromptAtom, 'Local draft edit')
    })
    window.dispatchEvent(new Event('beforeunload'))
    document.dispatchEvent(new Event('visibilitychange'))
    expect(flushSharedDraft).not.toHaveBeenCalled()
    await act(async () => {
      await result.current.saveDraft()
    })
    expect(flushSharedDraft).toHaveBeenCalledOnce()
    unmount()
    expect(composerPutMutationFn).not.toHaveBeenCalled()
  })

  it('preserves local edits and stops publication when synchronization fails', async () => {
    flushSharedDraft.mockRejectedValueOnce(new Error('offline'))
    const { result, store } = renderUseAgentConfigureSync({ currentModel: configuredModel })
    act(() => {
      store.set(agentComposerPromptAtom, 'Keep this draft')
    })
    await act(async () => {
      await expect(result.current.publishDraft()).rejects.toThrow('offline')
    })
    expect(store.get(agentComposerDraftAtom).prompt).toBe('Keep this draft')
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith('offline')
  })

  it('rejects an explicit save if the shared draft cannot be acknowledged', async () => {
    flushSharedDraft.mockRejectedValueOnce(new Error('sync failed'))
    const { result } = renderUseAgentConfigureSync()
    await act(async () => {
      await expect(result.current.saveDraft()).rejects.toThrow('sync failed')
    })
    expect(toastMock.error).toHaveBeenCalledWith('common.api.actionFailed')
  })

  it('should show the translated reason when an explicit save fails', async () => {
    const error = createHttpError(new Response(null, { status: 409 }), {
      code: 'agent_version_conflict_error',
      message: 'Server says why',
    })
    flushSharedDraft.mockRejectedValueOnce(error)
    const { result, store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Run prompt',
      })
    })

    await expect(result.current.saveDraft()).rejects.toBe(error)
    expect(toastMock.error).toHaveBeenCalledWith('requestErrors.code.agent_version_conflict_error')
  })

  it('checks release permission again after awaiting the synchronization barrier', async () => {
    const ack = createDeferredPromise<void>()
    flushSharedDraft.mockReturnValueOnce(ack.promise)
    const { result, queryClient } = renderUseAgentConfigureSync({ currentModel: configuredModel })
    let publishing!: Promise<AgentConfigurePublishResult | false>
    act(() => {
      publishing = result.current.publishDraft()
    })
    await act(async () => {
      await Promise.resolve()
    })
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      createAgentFixture({ permission_keys: [AgentPermission.Edit] }),
    )
    await act(async () => {
      ack.resolve()
      expect(await publishing).toBe(false)
    })
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
  })

  it('should toast and skip publish when no model is configured', async () => {
    const { result, store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Published prompt',
      })
    })

    await act(async () => {
      await result.current.publishDraft()
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(trackEventMock).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith('modelProvider.modelProvider.selectModel')
  })

  it.each([
    ['agent_tool_declaration_not_found', 'google', 'tools.agentTool.providerUnavailable'],
    ['agent_tool_config_invalid', 'google', 'tools.agentTool.invalid'],
    ['agent_tool_no_options', 'audio', 'tools.agentTool.audio'],
    ['agent_tool_no_options', 'google', 'tools.agentTool.noOptions'],
    ['unknown_code', 'google', 'Replace the operation.'],
  ])(
    'blocks preview and publish for server error %s from %s',
    async (code, providerId, message) => {
      const operation = providerId === 'audio' ? 'tts' : 'search'
      toolProviderState.builtInTools = [
        {
          ...credentialRequiredProvider,
          id: providerId,
          name: providerId,
          team_credentials: {},
          is_team_authorization: true,
          tools: [
            {
              name: operation,
              label: credentialRequiredProvider.label,
              author: 'Google',
              description: credentialRequiredProvider.description,
              labels: [],
              output_schema: {},
              parameters: [],
            },
          ],
        },
      ]
      validateToolConfig.mockResolvedValue({
        result: 'invalid',
        tool_issues: [
          {
            severity: 'error',
            code,
            provider_id: providerId,
            tool_name: operation,
            remediation: 'Replace the operation.',
          },
        ],
      })
      const { result, store } = renderUseAgentConfigureSync({ currentModel: configuredModel })
      act(() => {
        store.set(agentComposerDraftAtom, {
          ...store.get(agentComposerDraftAtom),
          tools: [
            {
              kind: 'provider',
              id: providerId,
              name: providerId,
              providerType: 'builtin',
              credentialVariant: 'none',
              iconClassName: '',
              actions: [
                {
                  id: `${providerId}:${operation}`,
                  name: operation,
                  toolName: operation,
                  description: '',
                },
              ],
            },
          ],
        })
      })
      await act(async () => {
        expect(await result.current.publishDraft()).toBe(false)
        await expect(result.current.preparePreview()).rejects.toThrow()
      })
      expect(validateToolConfig).toHaveBeenCalledTimes(2)
      expect(publishAgentMutationFn).not.toHaveBeenCalled()
      expect(toastMock.error).toHaveBeenCalledWith(`${operation} · ${message}`)
    },
  )

  it('should toast and skip publish when a configured tool is not installed', async () => {
    vi.useFakeTimers()
    onTestFinished(() => {
      vi.useRealTimers()
    })
    marketplacePluginState.label = {
      en_US: 'Jina',
    }
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        tools: [
          {
            id: 'langgenius/jina_tool/jina',
            kind: 'provider',
            name: 'langgenius/jina_tool/jina',
            iconClassName: 'i-custom-public-other-default-tool-icon',
            providerType: 'plugin',
            credentialType: 'unauthorized',
            credentialVariant: 'unauthorized',
            actions: [],
          },
        ],
      } satisfies AgentSoulConfigFormState)
    })

    await act(() => vi.advanceTimersByTimeAsync(0))
    await act(async () => {
      await result.current.publishDraft()
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(trackEventMock).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith(
      'workflow.nodes.agent.toolNotInstallTooltip:{"tool":"Jina"}',
    )
  })

  it('should toast and skip publish when a configured tool is not authorized', async () => {
    toolProviderState.builtInTools = [credentialRequiredProvider]
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        tools: [
          {
            id: 'google',
            kind: 'provider',
            name: 'google',
            displayName: 'Google Tools',
            iconClassName: 'i-custom-public-other-default-tool-icon',
            providerType: 'builtin',
            credentialType: 'unauthorized',
            credentialVariant: 'unauthorized',
            actions: [],
          },
        ],
      } satisfies AgentSoulConfigFormState)
    })

    await act(async () => {
      await result.current.publishDraft()
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(trackEventMock).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith(
      'workflow.nodes.agent.toolNotAuthorizedTooltip:{"tool":"Google Tools"}',
    )
  })

  it('should show the API error message when publishing fails', async () => {
    const responseError = new Response(
      JSON.stringify({
        code: 'invalid_model_credentials',
        message: 'Model credential validation failed',
        status: 400,
      }),
      {
        headers: {
          'Content-Type': 'application/json',
        },
        status: 400,
        statusText: 'Bad Request',
      },
    )
    const apiError = await httpErrorFromResponse(responseError)
    publishAgentMutationFn.mockRejectedValueOnce(apiError)
    const { result } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })

    await expect(result.current.publishDraft()).rejects.toBe(apiError)

    expect(toastMock.error).toHaveBeenCalledWith('Model credential validation failed')
  })

  it('should show the default error when publish rejection has no message', async () => {
    publishAgentMutationFn.mockRejectedValueOnce({ code: 'publish_failed' })
    const { result } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })

    await expect(result.current.publishDraft()).rejects.toEqual({ code: 'publish_failed' })

    expect(toastMock.error).toHaveBeenCalledWith('common.api.actionFailed')
  })

  it('should skip publish while the Composer Query is unavailable', async () => {
    const { result } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
      enabled: false,
    })

    await act(async () => {
      await result.current.publishDraft()
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
  })

  it('should toast and skip publish when knowledge retrieval validation fails', async () => {
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        knowledgeRetrievals: [
          {
            id: 'retrieval-1',
            name: 'Docs Search',
            datasetRefs: [],
          },
        ],
      })
    })

    await act(async () => {
      await result.current.publishDraft()
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith(
      'common.errorMsg.fieldRequired:{"field":"agentV2.agentDetail.configure.knowledgeRetrieval.dialog.knowledge.label"}',
    )
  })

  it('validates Classic retrieval settings before publishing', async () => {
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        knowledgeRetrievals: [
          {
            id: 'retrieval-1',
            name: 'Docs Search',
            datasetRefs: [{ id: 'dataset-1', name: 'Docs' }],
            metadataFilterMode: MetadataFilteringModeEnum.automatic,
          },
        ],
      })
    })

    await act(async () => {
      await result.current.publishDraft()
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith(
      'agentV2.agentDetail.configure.knowledgeRetrieval.validation.metadataModelRequired',
    )
  })

  it('publishes the server draft without writing configuration when only release is granted', async () => {
    const { queryClient, result } = renderUseAgentConfigureSync({
      enabled: false,
      publishEnabled: true,
      currentModel: configuredModel,
    })
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      createAgentFixture({ permission_keys: [AgentPermission.ReleaseAndVersion] }),
    )
    await act(async () => {
      await expect(result.current.publishDraft()).resolves.toMatchObject({ kind: 'update' })
    })
    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).toHaveBeenCalledOnce()
    expect(toastMock.success).not.toHaveBeenCalled()
  })
})
