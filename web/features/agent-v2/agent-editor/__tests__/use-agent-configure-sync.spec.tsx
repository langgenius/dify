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
import { agentComposerFilesAtom } from '@/features/agent-v2/agent-composer/store-modules/files'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import { agentComposerSkillsAtom } from '@/features/agent-v2/agent-composer/store-modules/skills'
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

const composerPutRequestContexts = vi.hoisted(
  () => [] as Array<{ keepalive?: boolean } | undefined>,
)

const composerPutMutationOptions = vi.hoisted(() =>
  vi.fn(
    (options?: {
      context?: {
        keepalive?: boolean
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
      onSuccess?: (data: PublishAgentResponse, variables: PublishAgentVariables) => void
    }) => ({
      ...options,
      mutationFn: async (variables: PublishAgentVariables) => {
        return publishAgentMutationFn(variables)
      },
    }),
  ),
)

function setDocumentVisibilityState(visibilityState: DocumentVisibilityState) {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    value: visibilityState,
  })
}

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
  suspend = false,
}: {
  agentName?: Parameters<typeof useAgentConfigureSync>[0]['agentName']
  composerState?: ReturnType<typeof createComposerState>
  baseConfig?: Parameters<typeof useAgentConfigureSync>[0]['baseConfig']
  currentModel?: AgentSoulConfigFormState['model']
  enabled?: boolean
  publishEnabled?: boolean
  suspend?: boolean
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
  const pendingRender = new Promise<void>(() => {})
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
        const sync = useAgentConfigureSync({
          agentId: 'agent-1',
          agentName: props.agentName,
          baseConfig: props.baseConfig,
          enabled: props.enabled,
          publishEnabled: publishEnabled ?? props.enabled,
        })
        // oxlint-disable-next-line typescript/only-throw-error -- React Suspense requires throwing a thenable/Promise to suspend rendering.
        if (props.suspend) throw pendingRender

        return sync
      },
      {
        initialProps: {
          agentName,
          baseConfig: baseConfig ?? composerState?.agent_soul,
          currentModel,
          enabled,
          suspend,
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

async function editDuringAutosave() {
  const composerState = createComposerState({ prompt: { system_prompt: 'Original' } }, 'revision-1')
  const { store, unmount } = renderUseAgentConfigureSync({ composerState })
  const firstSave = createDeferredPromise<typeof composerState>()
  composerPutMutationFn.mockReturnValueOnce(firstSave.promise)
  await act(async () => {
    store.set(agentComposerPromptAtom, 'First edit')
    await vi.advanceTimersByTimeAsync(5000)
  })
  act(() => store.set(agentComposerPromptAtom, 'Latest edit'))

  return {
    store,
    unmount,
    finishFirstSave: () =>
      firstSave.resolve(
        createComposerState({ prompt: { system_prompt: 'First edit' } }, 'revision-2'),
      ),
  }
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
    vi.useFakeTimers()
    vi.clearAllMocks()
    composerPutRequestContexts.length = 0
    toolProviderState.builtInTools = []
    toolProviderState.customTools = []
    toolProviderState.mcpTools = []
    toolProviderState.workflowTools = []
    marketplacePluginState.label = undefined
  })

  afterEach(() => {
    setDocumentVisibilityState('visible')
    vi.useRealTimers()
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

  it('retries an Add once with a fresh key and revision after a file upload', async () => {
    const { result } = renderUseAgentConfigureSync({ composerState: createComposerState({}, 'r1') })
    const target = { id: previousCallableAgent.agent_id, kind: previousCallableAgent.kind }
    const afterUpload = createComposerState(
      {
        config_files: [{ name: 'notes.md', file_kind: 'upload_file' }],
      },
      'r2',
    )
    const unavailable = new TypeError('Response lost')
    composerGetQueryFn.mockResolvedValueOnce(afterUpload)
    composerPutMutationFn
      .mockRejectedValueOnce(createHttpError(new Response(null, { status: 409 })))
      .mockRejectedValueOnce(unavailable)
      .mockResolvedValueOnce(createComposerState({ call_agents: [previousCallableAgent] }, 'r3'))
    await act(async () => {
      await expect(result.current.addCallAgent(target)).rejects.toBe(unavailable)
      await expect(result.current.addCallAgent(target)).resolves.toBe(true)
    })
    const [initial, retry, replay] = composerPutMutationFn.mock.calls
    expect(initial?.[0].body).toMatchObject({ expected_config_revision: 'r1' })
    expect(retry?.[0].body).toMatchObject({ expected_config_revision: 'r2' })
    expect(retry?.[0].body).toHaveProperty('idempotency_key', expect.any(String))
    expect(retry?.[0].body).not.toEqual({ ...initial?.[0].body, expected_config_revision: 'r2' })
    expect(replay).toEqual(retry)
  })

  it('preserves a newly uploaded Skill when retrying removal and stops after a second conflict', async () => {
    const composerState = createComposerState({ call_agents: [previousCallableAgent] }, 'r1')
    const { result } = renderUseAgentConfigureSync({ composerState })
    const afterUpload = createComposerState(
      {
        ...composerState.agent_soul,
        config_skills: [
          { name: 'Review', description: 'Check work', file_kind: 'tool_file', file_id: 'file-1' },
        ],
      },
      'r2',
    )
    const conflict = createHttpError(new Response(null, { status: 409 }))
    composerGetQueryFn.mockResolvedValueOnce(afterUpload).mockResolvedValueOnce(afterUpload)
    composerPutMutationFn.mockRejectedValueOnce(conflict).mockRejectedValueOnce(conflict)
    await act(async () => {
      await expect(result.current.removeCallAgent(previousCallableAgent)).rejects.toBe(conflict)
    })
    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn.mock.calls[1]?.[0].body).toMatchObject({
      expected_config_revision: 'r2',
      agent_soul: { call_agents: [], config_skills: afterUpload.agent_soul.config_skills },
    })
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

  it.each(['remove', 'replace'])(
    'saves a newly mentioned Agent before %s in the same queue slot',
    async (action) => {
      const mentioned = { kind: reviewAgent.kind, agent_id: reviewAgent.id }
      const composerState = createComposerState({ call_agents: [mentioned] }, 'r1')
      const { result, store } = renderUseAgentConfigureSync({ composerState })
      const prompt = `Ask [§agent:${reviewAgent.id}:Review§]`
      const saved = createComposerState(
        { call_agents: [mentioned], prompt: { system_prompt: prompt } },
        'r2',
      )
      const remaining = action === 'remove' ? [] : [replacedCallableAgent]
      if (action === 'replace') callableCardQueryFn.mockResolvedValueOnce(replacementAgentCard)
      composerPutMutationFn
        .mockResolvedValueOnce(saved)
        .mockResolvedValueOnce(
          createComposerState({ ...saved.agent_soul, call_agents: remaining }, 'r3'),
        )
      act(() => store.set(agentComposerPromptAtom, prompt))
      await act(async () => {
        const change =
          action === 'remove'
            ? result.current.removeCallAgent(mentioned)
            : result.current.replaceCallAgent(mentioned, replacementCallableAgent)
        await expect(change).resolves.toBe(true)
        await vi.advanceTimersByTimeAsync(5000)
      })

      expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
      const [first, second] = composerPutMutationFn.mock.calls
      expect(first?.[0].body).toMatchObject({
        expected_config_revision: 'r1',
        agent_soul: { prompt: { system_prompt: prompt } },
      })
      expect(first?.[0].body.agent_soul).not.toHaveProperty('call_agents')
      expect(second?.[0].body).toMatchObject({
        expected_config_revision: 'r2',
        agent_soul: { prompt: { system_prompt: prompt }, call_agents: remaining },
      })
    },
  )

  it('keeps a mentioned target when saving the new mention fails', async () => {
    const target = { kind: reviewAgent.kind, agent_id: reviewAgent.id }
    const composerState = createComposerState({ call_agents: [target] }, 'r1')
    const { result, store } = renderUseAgentConfigureSync({ composerState })
    const prompt = `Ask [§agent:${reviewAgent.id}:Review§]`
    const failure = new Error('Unavailable')
    composerPutMutationFn.mockRejectedValueOnce(failure)
    act(() => store.set(agentComposerPromptAtom, prompt))
    await act(async () => {
      await expect(result.current.removeCallAgent(target)).rejects.toBe(failure)
    })
    expect(composerPutMutationFn).toHaveBeenCalledOnce()
    expect(composerPutMutationFn.mock.calls[0]?.[0].body.agent_soul).not.toHaveProperty(
      'call_agents',
    )
    expect(store.get(agentComposerPromptAtom)).toBe(prompt)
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

  it.each(['after', 'during'] as const)(
    'uses the first tab’s saved revision when the second tab starts typing %s the refresh',
    async (timing) => {
      const composerState = createComposerState(
        { prompt: { system_prompt: 'Original' } },
        'revision-1',
      )
      const first = renderUseAgentConfigureSync({ composerState })
      const second = renderUseAgentConfigureSync({ composerState })
      const saved = createComposerState({ prompt: { system_prompt: 'First' } }, 'revision-2')
      const refresh = createDeferredPromise<typeof saved>()
      composerPutMutationFn.mockResolvedValueOnce(saved)
      composerGetQueryFn.mockReturnValueOnce(refresh.promise)

      await act(async () => {
        first.store.set(agentComposerPromptAtom, 'First')
        await vi.advanceTimersByTimeAsync(5000)
      })
      await act(async () => {
        await vi.waitFor(() => expect(composerGetQueryFn).toHaveBeenCalledOnce())
      })
      if (timing === 'during') {
        act(() => second.store.set(agentComposerPromptAtom, 'Second'))
      }
      await act(async () => {
        refresh.resolve(saved)
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(second.store.get(agentComposerSavedDraftAtom)?.prompt).toBe('First')
      expect(second.store.get(agentComposerPromptAtom)).toBe(
        timing === 'after' ? 'First' : 'Second',
      )
      if (timing === 'after') {
        act(() => second.store.set(agentComposerPromptAtom, 'Second'))
      }
      expect(second.store.get(agentComposerPromptAtom)).toBe('Second')
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000)
      })
      expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
      expect(composerPutMutationFn.mock.calls[1]?.[0].body).toMatchObject({
        expected_config_revision: 'revision-2',
        agent_soul: { prompt: { system_prompt: 'Second' } },
      })
    },
  )

  it('keeps a dirty tab on its original revision when another tab saves', async () => {
    const composerState = createComposerState(
      { prompt: { system_prompt: 'Original' } },
      'revision-1',
    )
    const first = renderUseAgentConfigureSync({ composerState })
    const dirty = renderUseAgentConfigureSync({ composerState })
    const clean = renderUseAgentConfigureSync({ composerState })
    const saved = createComposerState({ prompt: { system_prompt: 'First' } }, 'revision-2')
    composerPutMutationFn.mockResolvedValueOnce(saved)
    composerGetQueryFn.mockResolvedValueOnce(saved)

    await act(async () => {
      dirty.store.set(agentComposerPromptAtom, 'Unfinished')
      first.store.set(agentComposerPromptAtom, 'First')
      await first.result.current.saveDraft()
      await vi.waitFor(() => expect(clean.store.get(agentComposerPromptAtom)).toBe('First'))
    })

    expect(composerGetQueryFn).toHaveBeenCalledOnce()
    expect(dirty.store.get(agentComposerPromptAtom)).toBe('Unfinished')
    expect(dirty.store.get(agentComposerSavedDraftAtom)?.prompt).toBe('Original')
    await act(async () => {
      await dirty.result.current.saveDraft()
    })
    expect(composerPutMutationFn.mock.calls[1]?.[0].body).toMatchObject({
      expected_config_revision: 'revision-1',
    })
  })

  it('retries a draft save when the intervening revision only changed preserved fields', async () => {
    const composerState = createComposerState(
      { call_agents: [{ agent_id: 'agent-2', kind: 'dify' }], allow_temporary_agents: true },
      'revision-1',
    )
    const { result, store } = renderUseAgentConfigureSync({ composerState })
    composerPutMutationFn.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 409 })),
    )
    composerGetQueryFn.mockResolvedValueOnce(
      createComposerState(
        {
          ...composerState.agent_soul,
          call_agents: [],
          config_files: [{ name: 'notes.md', file_kind: 'upload_file' }],
        },
        'revision-2',
      ),
    )
    act(() => {
      store.set(agentComposerPromptAtom, 'New local prompt')
    })

    await act(async () => {
      await result.current.saveDraft()
    })
    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn.mock.calls[0]?.[0].body).toMatchObject({
      expected_config_revision: 'revision-1',
    })
    const request = composerPutMutationFn.mock.calls[1]?.[0]
    expect(request?.body).toMatchObject({
      expected_config_revision: 'revision-2',
      agent_soul: { prompt: { system_prompt: 'New local prompt' } },
    })
    expect(request?.body.agent_soul).not.toHaveProperty('call_agents')
    expect(request?.body.agent_soul).not.toHaveProperty('allow_temporary_agents')
    expect(request?.body.agent_soul).not.toHaveProperty('config_files')
    expect(result.current.hasDraftConflict).toBe(false)
  })

  it('pauses writes and warns before leaving when autosave conflicts with another editor', async () => {
    const composerState = createComposerState(
      { prompt: { system_prompt: 'Original' } },
      'revision-1',
    )
    const { result, store, unmount } = renderUseAgentConfigureSync({ composerState })
    const conflict = createHttpError(new Response(null, { status: 409 }))
    composerPutMutationFn.mockRejectedValueOnce(conflict)
    composerGetQueryFn.mockResolvedValueOnce(
      createComposerState({ prompt: { system_prompt: 'Remote' } }, 'revision-2'),
    )

    await act(async () => {
      store.set(agentComposerPromptAtom, 'Local')
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(result.current.hasDraftConflict).toBe(true)
    await act(async () => {
      store.set(agentComposerPromptAtom, 'Second local edit')
      await vi.advanceTimersByTimeAsync(5000)
      await expect(result.current.saveDraft()).rejects.toBe(conflict)
    })
    expect(result.current.hasDraftConflict).toBe(true)
    expect(store.get(agentComposerPromptAtom)).toBe('Second local edit')
    expect(store.get(agentComposerSavedDraftAtom)?.prompt).toBe('Original')
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(false)
    await act(async () => {
      unmount()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(composerPutMutationFn).toHaveBeenCalledOnce()
  })

  it('leaves conflicting local edits available when another editor changed an owned field', async () => {
    const composerState = createComposerState(
      { prompt: { system_prompt: 'Original prompt' } },
      'revision-1',
    )
    const { result, store } = renderUseAgentConfigureSync({ composerState })
    const conflict = createHttpError(new Response(null, { status: 409 }))
    composerPutMutationFn.mockRejectedValueOnce(conflict)
    composerGetQueryFn.mockResolvedValueOnce(
      createComposerState({ prompt: { system_prompt: 'Someone else edited' } }, 'revision-2'),
    )
    act(() => {
      store.set(agentComposerPromptAtom, 'Local edits')
    })

    await act(async () => {
      await expect(result.current.saveDraft()).rejects.toBe(conflict)
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
    expect(store.get(agentComposerPromptAtom)).toBe('Local edits')
  })

  it('should automatically save configure changes without overwriting server-owned files', async () => {
    const { queryClient, store } = renderUseAgentConfigureSync()
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      createAgentFixture({ name: 'Agent', permission_keys: Object.values(AgentPermission) }),
    )

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Draft only prompt',
        files: [{ id: 'stale.md', name: 'stale.md', icon: 'markdown', fileId: 'stale-upload' }],
      })
    })

    expect(
      queryClient.getQueryData(
        consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      ),
    ).toEqual(
      createAgentFixture({ name: 'Agent', permission_keys: Object.values(AgentPermission) }),
    )
    expect(composerPutMutationFn).not.toHaveBeenCalled()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        params: {
          agent_id: 'agent-1',
        },
        body: expect.objectContaining({
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Draft only prompt',
            }),
          }),
        }),
      }),
    )
    expect(composerPutMutationFn.mock.calls[0]?.[0]).not.toHaveProperty(
      'body.agent_soul.config_files',
    )
    expect(
      queryClient.getQueryData(
        consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      ),
    ).toEqual(
      createAgentFixture({ name: 'Agent', permission_keys: Object.values(AgentPermission) }),
    )
  })

  it('should autosave only the latest committed Agent configuration', async () => {
    const committedProps = {
      agentName: 'Agent',
      baseConfig: {
        app_features: {
          file_upload: {
            enabled: true,
          },
        },
      },
      currentModel: configuredModel,
      enabled: true,
      suspend: false,
    }
    const nextProps = {
      agentName: 'Agent',
      baseConfig: {
        app_features: {
          file_upload: {
            enabled: false,
          },
        },
      },
      currentModel: {
        provider: 'langgenius/anthropic/anthropic',
        model: 'claude-3-5-sonnet',
      },
      enabled: true,
      suspend: true,
    }
    const { rerender, store } = renderUseAgentConfigureSync(committedProps)

    rerender(nextProps)
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Draft while the next configuration is pending',
      })
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            app_features: expect.objectContaining({
              file_upload: expect.objectContaining({ enabled: true }),
            }),
            model: expect.objectContaining({
              model: 'gpt-4o-mini',
              model_provider: 'langgenius/openai/openai',
            }),
          }),
        }),
      }),
    )

    rerender({ ...nextProps, suspend: false })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Draft after the next configuration commits',
        model: nextProps.currentModel,
      })
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            app_features: expect.objectContaining({
              file_upload: expect.objectContaining({ enabled: false }),
            }),
            model: expect.objectContaining({
              model: 'claude-3-5-sonnet',
              model_provider: 'langgenius/anthropic/anthropic',
            }),
          }),
        }),
      }),
    )
  })

  it('should cancel pending autosave when the draft returns to the saved baseline', async () => {
    const { queryClient, store } = renderUseAgentConfigureSync()
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      createAgentFixture({ name: 'Agent', permission_keys: Object.values(AgentPermission) }),
    )

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Temporary prompt',
      })
    })
    act(() => {
      store.set(agentComposerDraftAtom, defaultAgentSoulConfigFormState)
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(
      queryClient.getQueryData(
        consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      ),
    ).toEqual(
      createAgentFixture({ name: 'Agent', permission_keys: Object.values(AgentPermission) }),
    )
  })

  it.each(['leaving Configure', 'hiding the tab twice'])(
    'saves the latest edit once against the completed autosave revision when %s',
    async (action) => {
      const { store, unmount, finishFirstSave } = await editDuringAutosave()
      await act(async () => {
        if (action === 'leaving Configure') {
          unmount()
        } else {
          for (const state of ['hidden', 'visible', 'hidden'] as const) {
            setDocumentVisibilityState(state)
            document.dispatchEvent(new Event('visibilitychange'))
          }
        }
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(composerPutMutationFn).toHaveBeenCalledOnce()
      expect(composerPutMutationFn.mock.calls[0]?.[0].body).toMatchObject({
        expected_config_revision: 'revision-1',
        agent_soul: { prompt: { system_prompt: 'First edit' } },
      })

      await act(async () => {
        finishFirstSave()
        await vi.advanceTimersByTimeAsync(5000)
      })
      expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
      expect(composerPutMutationFn.mock.calls[1]?.[0].body).toMatchObject({
        expected_config_revision: 'revision-2',
        agent_soul: { prompt: { system_prompt: 'Latest edit' } },
      })
      expect(store.get(agentComposerSavedDraftAtom)?.prompt).toBe('Latest edit')
    },
  )

  it('guards a real unload until the queued edit can use the preceding save revision', async () => {
    const { store, finishFirstSave } = await editDuringAutosave()
    const unload = new Event('beforeunload', { cancelable: true })
    await act(async () => {
      setDocumentVisibilityState('hidden')
      document.dispatchEvent(new Event('visibilitychange'))
      window.dispatchEvent(unload)
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(unload.defaultPrevented).toBe(true)
    expect(composerPutMutationFn).toHaveBeenCalledOnce()

    await act(async () => {
      finishFirstSave()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(composerPutRequestContexts).toEqual([undefined, { keepalive: true }])
    expect(composerPutMutationFn.mock.calls[1]?.[0].body).toMatchObject({
      expected_config_revision: 'revision-2',
    })
    expect(store.get(agentComposerSavedDraftAtom)?.prompt).toBe('Latest edit')
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true)
  })

  it('does not replay a queued edit over a newer prompt from another editor', async () => {
    const { store, finishFirstSave } = await editDuringAutosave()
    composerPutMutationFn.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 409 })),
    )
    composerGetQueryFn.mockResolvedValueOnce(
      createComposerState({ prompt: { system_prompt: 'Another editor' } }, 'revision-3'),
    )
    await act(async () => {
      setDocumentVisibilityState('hidden')
      document.dispatchEvent(new Event('visibilitychange'))
      finishFirstSave()
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn.mock.calls[1]?.[0].body).toMatchObject({
      expected_config_revision: 'revision-2',
      agent_soul: { prompt: { system_prompt: 'Latest edit' } },
    })
    expect(store.get(agentComposerPromptAtom)).toBe('Latest edit')
    expect(store.get(agentComposerSavedDraftAtom)?.prompt).toBe('First edit')
  })

  it('should save dirty draft once when the page is closing', async () => {
    const saveDeferred = createDeferredPromise<{ agent_soul: Record<string, unknown> }>()
    composerPutMutationFn.mockReturnValueOnce(saveDeferred.promise)
    const { store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Closing prompt',
        files: [{ id: 'stale.md', name: 'stale.md', icon: 'markdown', fileId: 'stale-upload' }],
      })
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()

    await act(async () => {
      setDocumentVisibilityState('hidden')
      document.dispatchEvent(new Event('visibilitychange'))
      window.dispatchEvent(new Event('beforeunload'))
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
    expect(composerPutMutationFn.mock.calls[0]?.[0]).not.toHaveProperty(
      'body.agent_soul.config_files',
    )
    expect(composerPutRequestContexts).toEqual([{ keepalive: true }])
    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        params: {
          agent_id: 'agent-1',
        },
        body: expect.objectContaining({
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Closing prompt',
            }),
          }),
        }),
      }),
    )

    await act(async () => {
      saveDeferred.resolve({ agent_soul: {} })
      await Promise.resolve()
    })
  })

  it('should keep page-close saving enabled until a disabled configuration commits', async () => {
    const committedProps = {
      agentName: 'Agent',
      baseConfig: undefined,
      currentModel: configuredModel,
      enabled: true,
      suspend: false,
    }
    const disabledProps = {
      ...committedProps,
      enabled: false,
      suspend: true,
    }
    const { rerender, store } = renderUseAgentConfigureSync(committedProps)

    rerender(disabledProps)
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Committed draft before closing',
      })
    })
    await act(async () => {
      window.dispatchEvent(new Event('beforeunload'))
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
    expect(composerPutMutationFn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Committed draft before closing',
            }),
          }),
        }),
      }),
    )

    rerender({ ...disabledProps, suspend: false })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Disabled draft after commit',
      })
    })
    await act(async () => {
      window.dispatchEvent(new Event('beforeunload'))
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
  })

  it('should dispatch the latest keepalive save while an earlier save is pending', async () => {
    const saveDeferred = createDeferredPromise<{ agent_soul: Record<string, unknown> }>()
    composerPutMutationFn.mockReturnValueOnce(saveDeferred.promise)
    const { result, store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Explicit save prompt',
      })
    })

    let saveDraftPromise!: Promise<void>
    act(() => {
      saveDraftPromise = result.current.saveDraft()
    })
    await act(async () => {
      await Promise.resolve()
    })
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Latest closing prompt',
      })
    })
    await act(async () => {
      window.dispatchEvent(new Event('beforeunload'))
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutRequestContexts).toEqual([undefined, { keepalive: true }])
    expect(composerPutMutationFn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Latest closing prompt',
            }),
          }),
        }),
      }),
    )

    await act(async () => {
      saveDeferred.resolve({ agent_soul: {} })
      await saveDraftPromise
      await Promise.resolve()
    })
    expect(store.get(agentComposerSavedDraftAtom)?.prompt).toBe('Latest closing prompt')
  })

  it('should repeat an in-flight explicit save with keepalive before unload', async () => {
    const saveDeferred = createDeferredPromise<{ agent_soul: Record<string, unknown> }>()
    composerPutMutationFn.mockReturnValueOnce(saveDeferred.promise)
    const { result, store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Pending explicit save',
      })
    })

    let saveDraftPromise!: Promise<void>
    act(() => {
      saveDraftPromise = result.current.saveDraft()
    })
    await act(async () => {
      await Promise.resolve()
    })

    await act(async () => {
      window.dispatchEvent(new Event('beforeunload'))
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutRequestContexts).toEqual([undefined, { keepalive: true }])

    await act(async () => {
      saveDeferred.resolve({ agent_soul: {} })
      await saveDraftPromise
      await Promise.resolve()
    })
  })

  it('should save the latest dirty draft when Configure unmounts before autosave runs', async () => {
    const { store, unmount } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Route leave prompt',
      })
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()

    await act(async () => {
      unmount()
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        params: {
          agent_id: 'agent-1',
        },
        body: expect.objectContaining({
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Route leave prompt',
            }),
          }),
        }),
      }),
    )
  })

  it('should not save the same draft again when Configure unmounts during an explicit save', async () => {
    const saveDeferred = createDeferredPromise<{ agent_soul: Record<string, unknown> }>()
    composerPutMutationFn.mockReturnValueOnce(saveDeferred.promise)
    const { result, store, unmount } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Switching prompt',
      })
    })

    let saveDraftPromise!: Promise<void>
    act(() => {
      saveDraftPromise = result.current.saveDraft()
    })
    await act(async () => {
      await Promise.resolve()
    })
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)

    unmount()
    await act(async () => {
      saveDeferred.resolve({ agent_soul: {} })
      await saveDraftPromise
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
  })

  it('should leave file persistence to the file API when autosaving file changes', async () => {
    const { store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        files: [
          {
            id: 'uploaded.md',
            name: 'uploaded.md',
            icon: 'markdown',
            fileId: 'drive-file-1',
            configName: 'uploaded.md',
          },
        ],
      })
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            config_skills: [],
          }),
        }),
      }),
    )
    expect(composerPutMutationFn.mock.calls[0]?.[0]).not.toHaveProperty(
      'body.agent_soul.config_files',
    )
    expect(store.get(agentComposerFilesAtom)).toEqual([
      expect.objectContaining({ name: 'uploaded.md', fileId: 'drive-file-1' }),
    ])
  })

  it('should preserve uploaded skills when prompt is updated immediately after upload', async () => {
    const { store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerSkillsAtom, [
        {
          id: 'Tender Analyzer',
          name: 'Tender Analyzer',
          description: 'Extracts tender requirements.',
          fileId: 'tool-file-1',
          hash: 'sha256:skill-1',
          mimeType: 'application/zip',
          size: 42,
        },
      ])
      store.set(agentComposerPromptAtom, 'Use [§skill:Tender Analyzer:Tender Analyzer§]')
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Use [§skill:Tender Analyzer:Tender Analyzer§]',
            }),
            config_skills: [
              {
                description: 'Extracts tender requirements.',
                file_id: 'tool-file-1',
                file_kind: 'tool_file',
                hash: 'sha256:skill-1',
                mime_type: 'application/zip',
                name: 'Tender Analyzer',
                size: 42,
              },
            ],
          }),
        }),
      }),
    )
  })

  it('should preserve uploaded files when prompt is updated immediately after upload', async () => {
    const { store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerFilesAtom, [
        {
          id: 'uploaded.md',
          name: 'uploaded.md',
          icon: 'markdown',
          fileId: 'drive-file-1',
          configName: 'uploaded.md',
          hash: 'sha256:file-1',
          mimeType: 'text/markdown',
          size: 5,
        },
      ])
      store.set(agentComposerPromptAtom, 'Use [§file:uploaded.md:uploaded.md§]')
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Use [§file:uploaded.md:uploaded.md§]',
            }),
            config_skills: [],
          }),
        }),
      }),
    )
    expect(composerPutMutationFn.mock.calls[0]?.[0]).not.toHaveProperty(
      'body.agent_soul.config_files',
    )
    expect(store.get(agentComposerFilesAtom)).toEqual([
      expect.objectContaining({ name: 'uploaded.md', fileId: 'drive-file-1' }),
    ])
  })

  it('should autosave when knowledge retrieval validation fails', async () => {
    const { store } = renderUseAgentConfigureSync()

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
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
  })

  it('should keep autosave failures silent and leave the local draft dirty', async () => {
    composerPutMutationFn.mockRejectedValueOnce(new Error('save failed'))
    const { store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Unsaved autosave prompt',
      })
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
    expect(store.get(agentComposerDraftAtom).prompt).toBe('Unsaved autosave prompt')
    expect(toastMock.error).not.toHaveBeenCalled()
    expect(composerPutRequestContexts).toEqual([undefined])
  })

  it('should save the latest draft immediately when requested', async () => {
    const { result, store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Run prompt',
      })
    })

    await act(async () => {
      await result.current.saveDraft()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        params: {
          agent_id: 'agent-1',
        },
        body: expect.objectContaining({
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Run prompt',
            }),
          }),
        }),
      }),
    )
  })

  it('should reject explicit save requests when the draft cannot be saved', async () => {
    composerPutMutationFn.mockRejectedValueOnce(new Error('save failed'))
    const { result, store } = renderUseAgentConfigureSync()

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Run prompt',
      })
    })

    await expect(result.current.saveDraft()).rejects.toThrow('save failed')
    expect(store.get(agentComposerDraftAtom).prompt).toBe('Run prompt')
    expect(toastMock.error).toHaveBeenCalledWith('common.api.actionFailed')
  })

  it('should show the translated reason when an explicit save fails', async () => {
    const error = createHttpError(new Response(null, { status: 409 }), {
      code: 'agent_version_conflict_error',
      message: 'Server says why',
    })
    composerPutMutationFn.mockRejectedValueOnce(error)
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

  it('should not save the draft immediately when the composer draft is unchanged', async () => {
    const { queryClient, result } = renderUseAgentConfigureSync()
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      createAgentFixture({ name: 'Agent', permission_keys: Object.values(AgentPermission) }),
    )

    await act(async () => {
      await result.current.saveDraft()
    })

    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(
      queryClient.getQueryData(
        consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      ),
    ).toEqual(
      createAgentFixture({ name: 'Agent', permission_keys: Object.values(AgentPermission) }),
    )
  })

  it('saves a newly selected model from the draft without waiting for a render', async () => {
    const { result, store } = renderUseAgentConfigureSync()
    await act(async () => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        model: configuredModel,
      })
      await result.current.saveDraft()
    })
    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            model: expect.objectContaining({
              model_provider: configuredModel.provider,
              model: configuredModel.model,
            }),
          }),
        }),
      }),
    )
  })

  it('autosaves prompt edits without choosing a model and blocks publishing', async () => {
    const { result, store } = renderUseAgentConfigureSync()
    act(() => {
      store.set(agentComposerPromptAtom, 'New prompt')
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({ model: undefined }),
        }),
      }),
    )
    await act(async () => {
      await expect(result.current.publishDraft()).resolves.toBe(false)
    })
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith('modelProvider.modelProvider.selectModel')
  })

  it('should save the effective model before run when the form draft is unchanged', async () => {
    const { result } = renderUseAgentConfigureSync({
      baseConfig: {
        schema_version: 1,
        prompt: {
          system_prompt: '',
        },
      },
      currentModel: {
        provider: 'langgenius/openai/openai',
        model: 'gpt-4o-mini',
      },
    })

    await act(async () => {
      await result.current.saveDraft()
    })

    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            model: expect.objectContaining({
              model_provider: 'langgenius/openai/openai',
              model: 'gpt-4o-mini',
              plugin_id: 'langgenius/openai',
            }),
          }),
        }),
      }),
    )
  })

  it('should save draft manually when knowledge retrieval validation fails', async () => {
    const { result, store } = renderUseAgentConfigureSync()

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
      await result.current.saveDraft()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
  })

  it('should publish only when publishDraft is called explicitly', async () => {
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Published prompt',
      })
    })

    await act(async () => {
      await expect(result.current.publishDraft()).resolves.toMatchObject({ kind: 'update' })
    })

    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        params: {
          agent_id: 'agent-1',
        },
        body: expect.objectContaining({
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Published prompt',
            }),
          }),
        }),
      }),
    )
    expect(publishAgentMutationFn).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
      },
      body: {},
    })
    expect(trackEventMock).toHaveBeenCalledWith('app_published_time', {
      action_mode: 'app',
      app_id: 'agent-1',
      app_name: 'Agent',
      app_mode: 'agent-v2',
    })
    expect(store.get(agentComposerDraftAtom).model).toEqual(configuredModel)
    expect(store.get(agentComposerSavedDraftAtom)).toEqual(store.get(agentComposerDraftAtom))
    expect(toastMock.success).not.toHaveBeenCalled()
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

    // The tool label comes from the marketplace lookup, which resolves after the draft changes.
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

  it('should keep base config fallback fields from leaving the local draft dirty after publish', async () => {
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
      baseConfig: {
        app_features: {
          file_upload: {
            enabled: true,
          },
        },
      },
    })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Published prompt',
      })
    })

    await act(async () => {
      await result.current.publishDraft()
    })

    expect(publishAgentMutationFn).toHaveBeenCalledTimes(1)
    const savedDraft = store.get(agentComposerSavedDraftAtom)
    expect(store.get(agentComposerDraftAtom).appFeatures).toBeUndefined()
    expect(savedDraft?.appFeatures).toBeUndefined()
    expect(savedDraft).toEqual(store.get(agentComposerDraftAtom))
  })

  it('should reject publish and keep the publish mutation untouched when saving the draft fails', async () => {
    composerPutMutationFn.mockRejectedValueOnce(new Error('save failed'))
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Unpublished prompt',
      })
    })

    await expect(result.current.publishDraft()).rejects.toThrow('save failed')

    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.error).toHaveBeenCalledWith('save failed')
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

  it('publishes a valid Classic Knowledge Base binding', async () => {
    const { result, store } = renderUseAgentConfigureSync({ currentModel: configuredModel })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        knowledgeRetrievals: [
          {
            id: 'classic',
            name: 'Classic Docs',
            datasetRefs: [{ id: 'dataset-1', name: 'Docs' }],
          },
        ],
      })
    })

    await act(async () => {
      await expect(result.current.publishDraft()).resolves.toMatchObject({ kind: 'update' })
    })

    expect(composerPutMutationFn).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            knowledge: expect.objectContaining({
              sets: [expect.objectContaining({ id: 'classic' })],
            }),
          }),
        }),
      }),
    )
    expect(publishAgentMutationFn).toHaveBeenCalledTimes(1)
  })

  it('should pause autosave during publish and resume it for edits made in flight', async () => {
    const publishDeferred = createDeferredPromise<PublishAgentResponse>()
    publishAgentMutationFn.mockReturnValueOnce(publishDeferred.promise)
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Draft captured for publish',
      })
    })

    let publishPromise!: Promise<AgentConfigurePublishResult | false>
    act(() => {
      publishPromise = result.current.publishDraft()
    })
    await act(async () => {
      await Promise.resolve()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)
    expect(publishAgentMutationFn).toHaveBeenCalledTimes(1)
    expect(result.current.isPublishing).toBe(true)

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Edited while publish is pending',
      })
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(composerPutMutationFn).toHaveBeenCalledTimes(1)

    await act(async () => {
      publishDeferred.resolve({
        active_config_snapshot: {},
        active_config_snapshot_id: 'snapshot-1',
        result: 'success',
        publication_kind: 'update',
      })
      await publishPromise
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(result.current.isPublishing).toBe(false)
    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Edited while publish is pending',
            }),
          }),
        }),
      }),
    )
  })

  it('should dispatch a keepalive save for edits made while publish is pending', async () => {
    const publishDeferred = createDeferredPromise<PublishAgentResponse>()
    publishAgentMutationFn.mockReturnValueOnce(publishDeferred.promise)
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Draft captured for publish',
      })
    })

    let publishPromise!: Promise<AgentConfigurePublishResult | false>
    act(() => {
      publishPromise = result.current.publishDraft()
    })
    await act(async () => {
      await Promise.resolve()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(publishAgentMutationFn).toHaveBeenCalledTimes(1)

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Latest edit before closing',
      })
    })
    await act(async () => {
      window.dispatchEvent(new Event('beforeunload'))
      await Promise.resolve()
    })

    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutRequestContexts).toEqual([undefined, { keepalive: true }])
    expect(composerPutMutationFn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Latest edit before closing',
            }),
          }),
        }),
      }),
    )

    await act(async () => {
      publishDeferred.resolve({
        active_config_snapshot: {},
        active_config_snapshot_id: 'snapshot-1',
        result: 'success',
        publication_kind: 'update',
      })
      await publishPromise
      await Promise.resolve()
    })
  })

  it('should resume autosave for edits made while publish fails', async () => {
    const publishDeferred = createDeferredPromise<PublishAgentResponse>()
    publishAgentMutationFn.mockReturnValueOnce(publishDeferred.promise)
    const { result, store } = renderUseAgentConfigureSync({
      currentModel: configuredModel,
    })
    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Draft captured for failed publish',
      })
    })

    let publishPromise!: Promise<AgentConfigurePublishResult | false>
    act(() => {
      publishPromise = result.current.publishDraft()
    })
    await act(async () => {
      await Promise.resolve()
      await vi.advanceTimersByTimeAsync(0)
    })

    act(() => {
      store.set(agentComposerDraftAtom, {
        ...store.get(agentComposerDraftAtom),
        prompt: 'Edited while failed publish is pending',
      })
    })
    await act(async () => {
      publishDeferred.reject(new Error('publish failed'))
      await expect(publishPromise).rejects.toThrow('publish failed')
      await Promise.resolve()
      await Promise.resolve()
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })

    expect(result.current.isPublishing).toBe(false)
    expect(toastMock.error).toHaveBeenCalledTimes(1)
    expect(toastMock.error).toHaveBeenCalledWith('publish failed')
    expect(composerPutMutationFn).toHaveBeenCalledTimes(2)
    expect(composerPutMutationFn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          agent_soul: expect.objectContaining({
            prompt: expect.objectContaining({
              system_prompt: 'Edited while failed publish is pending',
            }),
          }),
        }),
      }),
    )
  })
  it('runs with no draft writes when edit permission is absent', async () => {
    const { queryClient, result, store, unmount } = renderUseAgentConfigureSync({
      enabled: false,
      currentModel: configuredModel,
    })
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      createAgentFixture({ permission_keys: [AgentPermission.TestAndRun] }),
    )
    act(() => {
      store.set(agentComposerPromptAtom, 'Unsaved local changes')
    })
    await act(async () => {
      await result.current.saveDraft()
      await vi.advanceTimersByTimeAsync(5000)
      window.dispatchEvent(new Event('beforeunload'))
      unmount()
    })
    expect(composerPutMutationFn).not.toHaveBeenCalled()
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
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

  it('does not flush dirty configuration after edit permission is revoked before unmount', async () => {
    const { queryClient, store, unmount } = renderUseAgentConfigureSync()
    act(() => {
      store.set(agentComposerPromptAtom, 'Dirty before revocation')
      queryClient.setQueryData(
        consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
        createAgentFixture({ permission_keys: [] }),
      )
      unmount()
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(composerPutMutationFn).not.toHaveBeenCalled()
  })

  it('cancels publishing without a success toast if release permission is revoked during save', async () => {
    const saving = createDeferredPromise<{ agent_soul: Record<string, unknown> }>()
    composerPutMutationFn.mockReturnValueOnce(saving.promise)
    const { queryClient, result } = renderUseAgentConfigureSync({ currentModel: configuredModel })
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
      saving.resolve({ agent_soul: {} })
      await publishing
    })
    expect(publishAgentMutationFn).not.toHaveBeenCalled()
    expect(toastMock.success).not.toHaveBeenCalled()
  })
})
