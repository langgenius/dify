import type { AgentAppComposerResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { PropsWithChildren } from 'react'
import type { AgentConfigurePublishResult } from '../use-agent-configure-sync'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import {
  zAgentAppComposerResponse,
  zCallTargetCardResponse,
  zCallTargetReferencesResponse,
} from '@dify/contracts/api/console/agent/zod.gen'
import { zToolProviderListResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createStore, Provider as JotaiProvider } from 'jotai'
import { queryClientAtom } from 'jotai-tanstack-query'
import { Suspense } from 'react'
import { CollectionType } from '@/app/components/tools/types'
import { MetadataFilteringModeEnum } from '@/app/components/workflow/nodes/knowledge-retrieval/types'
import { AgentPermission } from '@/features/agent-v2/acl'
import { agentSoulConfigToFormState } from '@/features/agent-v2/agent-composer/conversions'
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
const composerGetQueryFn = vi.hoisted(() => vi.fn())
const callableCardQueryFn = vi.hoisted(() => vi.fn())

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
    }): Promise<{ agent_soul: Record<string, unknown>; config_revision?: string }> => ({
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

vi.mock('@/context/language', () => ({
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

// boundary: isolate Composer reads and publication requests from the Console API.
vi.mock('@/service/console', async () => {
  const { consoleOperationStub } = await import('@/test/console/operation-hooks')
  const composerGet = consoleOperationStub('agent.byAgentId.composer.get')
  const callableCardGet = consoleOperationStub(
    'agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get',
  )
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
            get: {
              ...composerGet,
              queryOptions: (options: Parameters<typeof composerGet.queryOptions>[0]) => ({
                ...composerGet.queryOptions(options),
                queryFn: composerGetQueryFn,
              }),
            },
            put: {
              mutationOptions: composerPutMutationOptions,
            },
            callAgents: {
              references: {
                get: consoleOperationStub('agent.byAgentId.composer.callAgents.references.get'),
              },
              byKind: {
                byTargetId: {
                  card: {
                    get: {
                      ...callableCardGet,
                      queryOptions: (
                        options: Parameters<typeof callableCardGet.queryOptions>[0],
                      ) => ({
                        ...callableCardGet.queryOptions(options),
                        queryFn: callableCardQueryFn,
                      }),
                    },
                  },
                },
              },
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
  composerState,
  baseConfig,
  currentModel,
  enabled = true,
  publishEnabled,
}: {
  agentName?: Parameters<typeof useAgentConfigureSync>[0]['agentName']
  composerState?: ReturnType<typeof createComposerState>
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
  if (composerState)
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.composer.get.queryKey({
        input: { params: { agent_id: 'agent-1' } },
      }),
      composerState,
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
  const initialDraft = composerState
    ? agentSoulConfigToFormState(composerState.agent_soul)
    : currentModel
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
          baseConfig: baseConfig ?? composerState?.agent_soul,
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

function createComposerState(agentSoul: AgentAppComposerResponse['agent_soul'], revision: string) {
  return zAgentAppComposerResponse.parse({
    active_config_is_published: false,
    agent: {
      id: 'agent-1',
      name: 'Agent',
      description: '',
      scope: 'roster',
      status: 'active',
    },
    agent_soul: agentSoul,
    config_revision: revision,
    save_options: ['save_to_current_version'],
    variant: 'agent_app',
  })
}

const previousCallableAgent = { kind: 'dify', agent_id: 'agent-2' } as const
const keptCallableAgent = { kind: 'dify', agent_id: 'agent-3' } as const
const replacementCallableAgent = { kind: 'external', id: 'agent-4' } as const
const replacedCallableAgent = { kind: 'external', agent_id: replacementCallableAgent.id } as const

const reviewAgent = { id: '019b24ee-0119-7de9-842c-e08db29f44ac', kind: 'external' } as const

function renderReviewPrompt(configured: boolean) {
  return renderUseAgentConfigureSync({
    composerState: createComposerState(
      {
        model: {
          model: configuredModel.model,
          model_provider: configuredModel.provider,
          plugin_id: 'langgenius/openai',
        },
        prompt: { system_prompt: `Ask [§agent:${reviewAgent.id}:Review§]` },
        call_agents: configured ? [{ kind: reviewAgent.kind, agent_id: reviewAgent.id }] : [],
      },
      'revision-1',
    ),
  })
}

const referencesKey = consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryKey({
  input: { params: { agent_id: 'agent-1' } },
})

function reviewReferences(state: 'available' | 'disabled') {
  return zCallTargetReferencesResponse.parse({
    items: [{ target: reviewAgent, name: 'Contract review', state }],
  })
}

const replacementAgentCard = zCallTargetCardResponse.parse({
  target: replacementCallableAgent,
  can_edit: false,
  card: {
    name: 'Replacement Agent',
    description: '',
    inputs: [],
    input_modes: [],
    output_modes: [],
    skills: [],
    version_id: 'active-version',
  },
})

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

  it('replays an ambiguous Add with the original idempotency key and revision', async () => {
    const composerState = createComposerState({}, 'revision-1')
    const { result } = renderUseAgentConfigureSync({ composerState })
    const target = { id: 'agent-2', kind: 'dify' } as const
    const responseLost = new TypeError('Connection closed before the response')
    composerPutMutationFn.mockRejectedValueOnce(responseLost).mockResolvedValueOnce({
      agent_soul: { call_agents: [{ agent_id: target.id, kind: target.kind }] },
      config_revision: 'revision-2',
    })

    await act(async () => {
      await expect(result.current.addCallAgent(target)).rejects.toBe(responseLost)
    })
    const original = composerPutMutationFn.mock.calls[0]?.[0]
    expect(original).toEqual({
      params: { agent_id: 'agent-1' },
      body: {
        variant: 'agent_app',
        save_strategy: 'add_call_agent',
        candidate_agent_id: 'agent-2',
        candidate_kind: 'dify',
        expected_config_revision: 'revision-1',
        idempotency_key: expect.any(String),
      },
    })

    await act(async () => {
      await expect(result.current.addCallAgent(target)).resolves.toBe(true)
    })
    expect(composerPutMutationFn).toHaveBeenNthCalledWith(2, original)
  })

  it('rejects a replayed Add if another editor already removed the candidate', async () => {
    const { result } = renderUseAgentConfigureSync({ composerState: createComposerState({}, 'r1') })
    const target = { id: 'agent-2', kind: 'dify' } as const
    const unavailable = createHttpError(new Response(null, { status: 503 }))
    composerPutMutationFn
      .mockRejectedValueOnce(unavailable)
      .mockResolvedValueOnce(createComposerState({ call_agents: [keptCallableAgent] }, 'r3'))
      .mockResolvedValueOnce(
        createComposerState({ call_agents: [keptCallableAgent, previousCallableAgent] }, 'r4'),
      )

    await act(async () => {
      await expect(result.current.addCallAgent(target)).rejects.toBe(unavailable)
      await expect(result.current.addCallAgent(target)).resolves.toBe(false)
      await expect(result.current.addCallAgent(target)).resolves.toBe(true)
    })
    const [initial, replay, fresh] = composerPutMutationFn.mock.calls
    expect(replay).toEqual(initial)
    expect(fresh).not.toEqual(initial)
  })

  it('removes only the selected reference from the shared Composer draft', async () => {
    const target = { agent_id: 'agent-2', kind: 'external' } as const
    const kept = { agent_id: 'agent-3', kind: 'dify' } as const
    const composerState = createComposerState(
      { call_agents: [target, kept], allow_temporary_agents: true },
      'revision-1',
    )
    const { queryClient, result, store } = renderUseAgentConfigureSync({ composerState })
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.composer.get.queryKey({
        input: { params: { agent_id: 'agent-1' } },
      }),
      createComposerState(
        {
          ...composerState.agent_soul,
          prompt: { system_prompt: 'Newer shared prompt' },
        },
        'revision-2',
      ),
    )
    act(() => {
      store.set(agentComposerPromptAtom, 'Local unsaved prompt')
    })

    await act(async () => {
      await expect(result.current.removeCallAgent(target)).resolves.toBe(true)
    })
    expect(composerPutMutationFn).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: 'agent-1' },
      body: {
        variant: 'agent_app',
        save_strategy: 'save_to_current_version',
        expected_config_revision: 'revision-2',
        agent_soul: {
          call_agents: [kept],
          config_note: '',
          prompt: { system_prompt: 'Newer shared prompt' },
          schema_version: 1,
        },
      },
    })
    expect(store.get(agentComposerPromptAtom)).toBe('Local unsaved prompt')
  })

  it('replaces a callable agent in place with one revision-guarded write', async () => {
    const composerState = createComposerState(
      {
        call_agents: [previousCallableAgent, keptCallableAgent],
        allow_temporary_agents: true,
        prompt: { system_prompt: 'A shared prompt' },
      },
      'revision-1',
    )
    const { result, store } = renderUseAgentConfigureSync({ composerState })
    composerGetQueryFn.mockResolvedValueOnce(composerState)
    callableCardQueryFn.mockResolvedValueOnce(replacementAgentCard)

    act(() => {
      store.set(agentComposerPromptAtom, 'An unsaved prompt')
    })
    await act(async () => {
      await expect(
        result.current.replaceCallAgent(previousCallableAgent, replacementCallableAgent),
      ).resolves.toBe(true)
    })

    expect(composerPutMutationFn).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: 'agent-1' },
      body: {
        variant: 'agent_app',
        save_strategy: 'save_to_current_version',
        expected_config_revision: 'revision-1',
        agent_soul: {
          call_agents: [replacedCallableAgent, keptCallableAgent],
          config_note: '',
          prompt: { system_prompt: 'A shared prompt' },
          schema_version: 1,
        },
      },
    })
    expect(store.get(agentComposerPromptAtom)).toBe('An unsaved prompt')
  })

  it.each([
    ['the replacement is already selected', [previousCallableAgent, replacedCallableAgent]],
    ['the original reference no longer exists', [keptCallableAgent]],
  ] as const)('skips replacement when %s', async (_, callAgents) => {
    const composerState = createComposerState(
      { call_agents: [previousCallableAgent] },
      'revision-1',
    )
    const { result } = renderUseAgentConfigureSync({ composerState })
    composerGetQueryFn.mockResolvedValueOnce(
      createComposerState({ call_agents: [...callAgents] }, 'revision-2'),
    )

    await act(async () => {
      await expect(
        result.current.replaceCallAgent(previousCallableAgent, replacementCallableAgent),
      ).resolves.toBe(false)
    })

    expect(callableCardQueryFn).not.toHaveBeenCalled()
    expect(composerPutMutationFn).not.toHaveBeenCalled()
  })

  it('keeps the original reference when the replacement is no longer visible', async () => {
    const composerState = createComposerState(
      { call_agents: [previousCallableAgent] },
      'revision-1',
    )
    const { result } = renderUseAgentConfigureSync({ composerState })
    const unavailable = createHttpError(new Response(null, { status: 404 }))
    composerGetQueryFn.mockResolvedValueOnce(composerState)
    callableCardQueryFn.mockRejectedValueOnce(unavailable)

    await act(async () => {
      await expect(
        result.current.replaceCallAgent(previousCallableAgent, replacementCallableAgent),
      ).rejects.toBe(unavailable)
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
  })

  it('refreshes the draft after a stale replacement without overwriting another edit', async () => {
    const composerState = createComposerState(
      { call_agents: [previousCallableAgent] },
      'revision-1',
    )
    const { result } = renderUseAgentConfigureSync({ composerState })
    const conflict = createHttpError(new Response(null, { status: 409 }))
    composerGetQueryFn
      .mockResolvedValueOnce(composerState)
      .mockResolvedValueOnce(
        createComposerState({ call_agents: [keptCallableAgent] }, 'revision-2'),
      )
    callableCardQueryFn.mockResolvedValueOnce(replacementAgentCard)
    composerPutMutationFn.mockRejectedValueOnce(conflict)

    await act(async () => {
      await expect(
        result.current.replaceCallAgent(previousCallableAgent, replacementCallableAgent),
      ).rejects.toBe(conflict)
    })

    expect(composerGetQueryFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
  })

  it('recognizes a committed replacement after losing the response without replaying the write', async () => {
    const composerState = createComposerState(
      { call_agents: [previousCallableAgent, keptCallableAgent] },
      'revision-1',
    )
    const { result } = renderUseAgentConfigureSync({ composerState })
    composerGetQueryFn
      .mockResolvedValueOnce(composerState)
      .mockResolvedValueOnce(
        createComposerState(
          { call_agents: [replacedCallableAgent, keptCallableAgent] },
          'revision-2',
        ),
      )
    callableCardQueryFn.mockResolvedValueOnce(replacementAgentCard)
    composerPutMutationFn.mockRejectedValueOnce(
      new TypeError('Connection closed before the response'),
    )

    await act(async () => {
      await expect(
        result.current.replaceCallAgent(previousCallableAgent, replacementCallableAgent),
      ).resolves.toBe(true)
    })

    expect(composerGetQueryFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['enables', undefined, true],
    ['disables', true, false],
  ] as const)(
    '%s temporary agents with the latest shared draft revision',
    async (_, previous, enabled) => {
      const composerState = createComposerState(
        { allow_temporary_agents: previous, call_agents: [previousCallableAgent] },
        'revision-1',
      )
      const { result, store } = renderUseAgentConfigureSync({ composerState })
      composerGetQueryFn.mockResolvedValueOnce(
        createComposerState(
          {
            allow_temporary_agents: previous,
            call_agents: [keptCallableAgent],
            config_files: [{ name: 'notes.md', file_kind: 'upload_file' }],
            prompt: { system_prompt: 'Latest shared prompt' },
          },
          'revision-2',
        ),
      )
      act(() => {
        store.set(agentComposerPromptAtom, 'Unsaved local prompt')
      })

      await act(async () => {
        await expect(result.current.setAllowTemporaryAgents(enabled)).resolves.toBe(true)
      })

      expect(composerPutMutationFn).toHaveBeenCalledExactlyOnceWith({
        params: { agent_id: 'agent-1' },
        body: {
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          expected_config_revision: 'revision-2',
          agent_soul: {
            allow_temporary_agents: enabled,
            config_note: '',
            schema_version: 1,
            prompt: { system_prompt: 'Latest shared prompt' },
          },
        },
      })
      expect(store.get(agentComposerPromptAtom)).toBe('Unsaved local prompt')
    },
  )

  it('recognizes a committed temporary agent setting after losing the response', async () => {
    const composerState = createComposerState({}, 'revision-1')
    const { result } = renderUseAgentConfigureSync({ composerState })
    composerGetQueryFn
      .mockResolvedValueOnce(composerState)
      .mockResolvedValueOnce(createComposerState({ allow_temporary_agents: true }, 'revision-2'))
    composerPutMutationFn.mockRejectedValueOnce(
      new TypeError('Connection closed before the response'),
    )

    await act(async () => {
      await expect(result.current.setAllowTemporaryAgents(true)).resolves.toBe(true)
    })

    expect(composerGetQueryFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
  })

  it('refreshes the temporary agent setting after a revision conflict', async () => {
    const composerState = createComposerState({}, 'revision-1')
    const { result } = renderUseAgentConfigureSync({ composerState })
    const conflict = createHttpError(new Response(null, { status: 409 }))
    composerGetQueryFn
      .mockResolvedValueOnce(composerState)
      .mockResolvedValueOnce(
        createComposerState({ call_agents: [keptCallableAgent] }, 'revision-2'),
      )
    composerPutMutationFn.mockRejectedValueOnce(conflict)

    await act(async () => {
      await expect(result.current.setAllowTemporaryAgents(true)).rejects.toBe(conflict)
    })

    expect(composerGetQueryFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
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

  // spec: agent-v2-authoring/publish-with-a-prompt-reference-removed-from-call-agents
  it('blocks publication when a prompt still mentions an Agent removed from Call agents', async () => {
    const { result } = renderReviewPrompt(false)

    await act(async () => {
      await expect(result.current.publishDraft()).resolves.toBe(false)
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledExactlyOnceWith(
      'agentV2.agentDetail.configure.publishError.title',
      { description: 'Review · agentV2.agentDetail.configure.publishError.notConfigured' },
    )
  })

  // spec: agent-v2-authoring/publish-with-a-disabled-external-agent
  it('blocks publication when a previously available external Agent is now disabled', async () => {
    const { result, queryClient } = renderReviewPrompt(true)
    queryClient.setQueryDefaults(referencesKey, {
      staleTime: Infinity,
      queryFn: async () => reviewReferences('disabled'),
    })
    queryClient.setQueryData(referencesKey, reviewReferences('available'))

    await act(async () => {
      await expect(result.current.publishDraft()).resolves.toBe(false)
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledExactlyOnceWith(
      'agentV2.agentDetail.configure.publishError.title',
      { description: 'Contract review · agentRoster.external.filters.disabled' },
    )
  })

  it('reports a disabled Agent from the publish response when the reference lookup fails', async () => {
    const { result, queryClient } = renderReviewPrompt(true)
    const lookup = vi.fn().mockRejectedValue(new Error('Lookup failed'))
    queryClient.setQueryDefaults(referencesKey, { queryFn: lookup })
    const failure = createHttpError(new Response(null, { status: 400 }), {
      code: 'bad_request',
      status: 400,
      message: 'An Agent referenced by this configuration is unavailable.',
      details: {
        reason: 'invalid_call_agent_references',
        status: 'invalid',
        retryable: false,
        findings: [
          {
            reason: 'disabled',
            reference: { ...reviewAgent, name: 'Contract review' },
            can_edit: true,
            fix: { kind: 'agent_config', agent_id: 'agent-1' },
          },
        ],
      },
    })
    publishAgentMutationFn.mockRejectedValueOnce(failure)

    await act(async () => {
      await expect(result.current.publishDraft()).rejects.toBe(failure)
    })

    expect(lookup).toHaveBeenCalledTimes(1)
    expect(toastMock.error).toHaveBeenCalledExactlyOnceWith(
      'agentV2.agentDetail.configure.publishError.title',
      { description: 'Contract review · agentRoster.external.filters.disabled' },
    )
  })

  it('publishes when a previously disabled external Agent is available again', async () => {
    const { result, queryClient } = renderReviewPrompt(true)
    queryClient.setQueryDefaults(referencesKey, {
      staleTime: Infinity,
      queryFn: async () => reviewReferences('available'),
    })
    queryClient.setQueryData(referencesKey, reviewReferences('disabled'))

    await act(async () => {
      await expect(result.current.publishDraft()).resolves.toMatchObject({ kind: 'update' })
    })

    expect(publishAgentMutationFn).toHaveBeenCalledTimes(1)
    expect(toastMock.error).not.toHaveBeenCalled()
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
