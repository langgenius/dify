import type {
  AgentAppDetailWithSite,
  AgentConfigSnapshotSummaryResponse,
  AgentReferencingWorkflowResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import type { ComponentProps } from 'react'
import type { Mock } from 'vite-plus/test'
import { zAgentAppComposerResponse } from '@dify/contracts/api/console/agent/zod.gen'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  fireEvent,
  render as renderWithoutRouter,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createStore, Provider as JotaiProvider } from 'jotai'
import { defaultAgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import {
  agentComposerDraftAtom,
  agentComposerSavedDraftAtom,
} from '@/features/agent-v2/agent-composer/store'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppSiteFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { AgentConfigurePublishBar } from '../publish-bar'

const render = createRouterTestRenderer(renderWithoutRouter)

type PublishHandler = NonNullable<ComponentProps<typeof AgentConfigurePublishBar>['onPublish']>
type PublishMock = Mock<PublishHandler>

const restoreAccess = vi.hoisted(() => {
  const onUrlUpdate = vi.fn()
  const state: {
    canRestore: boolean
    plan: CloudPlan
    onUrlUpdate: typeof onUrlUpdate
  } = {
    canRestore: true,
    plan: 'professional',
    onUrlUpdate,
  }
  return state
})
vi.mock('@/features/agent-v2/permissions', () => ({
  useAgentPermissions: () => ({ canReleaseAndVersion: restoreAccess.canRestore }),
}))
vi.mock('@/features/system-features/state', async () => {
  const { atom } = await import('jotai')
  return { deploymentEditionAtom: atom('CLOUD') }
})

const mockFormatTimeFromNow = vi.hoisted(() => vi.fn(() => 'just now'))
const mockFormatTime = vi.hoisted(() => vi.fn((timestamp: number) => `formatted:${timestamp}`))
const restoreVersionMutation = vi.hoisted(() =>
  vi.fn(async (_input: unknown) => ({
    active_config_snapshot_id: 'snapshot-2',
    result: 'success',
  })),
)
const toastMock = vi.hoisted(() => ({
  error: vi.fn(),
  success: vi.fn(),
}))
const workflowReferences = vi.hoisted(() => ({
  fetchCount: 0,
  data: [] as AgentReferencingWorkflowResponse[],
  shouldFail: false,
  failure: undefined as Error | undefined,
}))
const agentDetail = vi.hoisted(() => ({ data: {} as Partial<AgentAppDetailWithSite> }))

const composerQuery = vi.hoisted(() => ({
  data: undefined as unknown,
  shouldFail: false,
  pending: undefined as Promise<void> | undefined,
}))

vi.mock('@/app/notifications', () => ({
  toast: toastMock,
}))

vi.mock('@/hooks/use-timestamp', () => ({
  default: () => ({
    formatTime: mockFormatTime,
  }),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'systemFeatures.get': async () => ({
        deployment_edition: 'CLOUD',
        webapp_auth: { enabled: false },
      }),
      'features.get': async () => ({ billing: { subscription: { plan: restoreAccess.plan } } }),
      'agent.byAgentId.get': async () => agentDetail.data,
      'agent.byAgentId.composer.get': async () => {
        if (composerQuery.shouldFail) throw new Error('Composer query failed')
        if (composerQuery.pending) await composerQuery.pending
        return composerQuery.data
      },
      'agent.byAgentId.referencingWorkflows.get': async () => {
        workflowReferences.fetchCount++
        if (workflowReferences.failure) throw workflowReferences.failure
        if (workflowReferences.shouldFail) throw new Error('Workflow references query failed')
        return { data: workflowReferences.data }
      },
      'agent.byAgentId.versions.byVersionId.restore.post': restoreVersionMutation,
    }),
  }
})

const activeConfigSnapshot: AgentConfigSnapshotSummaryResponse = {
  id: 'snapshot-1',
  agent_id: 'agent-1',
  version: 1,
  created_at: 1710000000,
}

const savedDraftWithFile = {
  ...defaultAgentSoulConfigFormState,
  tools: [
    {
      id: 'cli-1',
      kind: 'cli',
      name: 'Run tests',
      installCommand: 'pnpm test',
    },
  ],
} satisfies typeof defaultAgentSoulConfigFormState

const publishedReferences: AgentReferencingWorkflowResponse[] = [
  {
    app_id: 'app-python',
    app_status: 'normal',
    app_updated_at: 1710000100,
    app_mode: 'workflow',
    app_name: 'Python bug fixer',
    workflow_id: 'workflow-python',
    workflow_version: '1',
    node_ids: ['node-python'],
  },
  {
    app_id: 'app-translation',
    app_status: 'normal',
    app_icon: 'T',
    app_icon_background: '#E0F2FE',
    app_icon_type: 'emoji',
    app_mode: 'workflow',
    app_name: 'Translation Workflow',
    app_updated_at: 1710000200,
    workflow_id: 'workflow-translation',
    workflow_version: '1',
    node_ids: ['node-translation'],
  },
]

function createDeferredPromise() {
  let resolve!: () => void
  const promise = new Promise<void>((promiseResolve) => {
    resolve = promiseResolve
  })

  return { promise, resolve }
}

function renderPublishBar({
  agent = {},
  activeConfigIsPublished,
  activeConfigSnapshot,
  draftSavedAt,
  composerQueryAvailable = true,
  composerQueryFails = false,
  isPublishing,
  onPublish: providedOnPublish,
  onExitVersions = vi.fn(),
  onVersionRestored = vi.fn(),
  prompt = '',
  selectedVersionSnapshot,
  setupStore,
  usedByAppReferences = [],
}: {
  agent?: Partial<AgentAppDetailWithSite>
  activeConfigIsPublished?: boolean
  activeConfigSnapshot?: AgentConfigSnapshotSummaryResponse | null
  draftSavedAt?: number
  composerQueryAvailable?: boolean
  composerQueryFails?: boolean
  isPublishing?: boolean
  onPublish?: PublishMock
  onExitVersions?: Mock<() => void>
  onVersionRestored?: Mock<() => void | Promise<void>>
  prompt?: string
  selectedVersionSnapshot?: AgentConfigSnapshotSummaryResponse | null
  setupStore?: (store: ReturnType<typeof createStore>) => void
  usedByAppReferences?: AgentReferencingWorkflowResponse[]
} = {}) {
  agentDetail.data = agent
  workflowReferences.data = usedByAppReferences
  composerQuery.shouldFail = composerQueryFails
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  queryClient.setQueryData(
    consoleQuery.features.get.queryOptions({}).queryKey,
    createFeaturesFixture({
      billing: { subscription: { interval: '', plan: restoreAccess.plan } },
    }),
  )
  const { wrapper: NuqsWrapper } = createNuqsTestWrapper({ onUrlUpdate: restoreAccess.onUrlUpdate })
  queryClient.setQueryData(
    consoleQuery.agent.byAgentId.get.queryOptions({ input: { params: { agent_id: 'agent-1' } } })
      .queryKey,
    createAgentFixture(agent),
  )
  queryClient.setQueryData(
    systemFeaturesQueryOptions().queryKey,
    createSystemFeaturesFixture({
      deployment_edition: 'CLOUD',
      webapp_auth: { enabled: false },
    }),
  )
  const store = createStore()
  store.set(agentComposerPromptAtom, prompt)
  setupStore?.(store)
  const composerQueryKey = consoleQuery.agent.byAgentId.composer.get.queryKey({
    input: { params: { agent_id: 'agent-1' } },
  })
  const composerState = {
    active_config_is_published: activeConfigIsPublished ?? false,
    active_config_snapshot: activeConfigSnapshot,
    agent: {
      id: 'agent-1',
      name: 'Iris',
      description: '',
      scope: 'roster',
      status: 'active',
    },
    agent_soul: {
      schema_version: 1,
    },
    draft: draftSavedAt
      ? {
          agent_id: 'agent-1',
          draft_type: 'draft',
          id: 'draft-1',
          updated_at: draftSavedAt / 1000,
        }
      : null,
    save_options: ['save_to_current_version'],
    variant: 'agent_app',
  }
  composerQuery.data = composerState
  if (composerQueryAvailable) {
    queryClient.setQueryData(composerQueryKey, zAgentAppComposerResponse.parse(composerState))
  }

  const onPublish =
    providedOnPublish ??
    vi.fn<PublishHandler>(async () => ({
      kind: 'update',
      draft: store.get(agentComposerDraftAtom),
    }))

  const renderPublishBarTree = (nextProps?: {
    isPublishing?: boolean
    selectedVersionSnapshot?: AgentConfigSnapshotSummaryResponse | null
  }) => (
    <NuqsWrapper>
      <QueryClientProvider client={queryClient}>
        <JotaiProvider store={store}>
          <AgentConfigurePublishBar
            agentId="agent-1"
            agentName="Iris"
            isPublishing={nextProps?.isPublishing ?? isPublishing}
            selectedVersionSnapshot={
              nextProps?.selectedVersionSnapshot === undefined
                ? selectedVersionSnapshot
                : nextProps.selectedVersionSnapshot
            }
            onPublish={onPublish}
            onExitVersions={onExitVersions}
            onOpenVersions={vi.fn()}
            onVersionRestored={onVersionRestored}
          />
        </JotaiProvider>
      </QueryClientProvider>
    </NuqsWrapper>
  )
  const view = render(renderPublishBarTree())

  return {
    ...view,
    queryClient,
    store,
    onExitVersions,
    onPublish,
    onVersionRestored,
    rerenderPublishBar: renderPublishBarTree,
  }
}

vi.mock('@/hooks/use-format-time-from-now', () => ({
  useFormatTimeFromNow: () => ({ formatTimeFromNow: mockFormatTimeFromNow }),
}))

describe('AgentConfigurePublishBar', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    restoreAccess.canRestore = true
    restoreAccess.plan = 'professional'
    restoreVersionMutation.mockResolvedValue({
      active_config_snapshot_id: 'snapshot-2',
      result: 'success',
    })
    workflowReferences.data = []
    workflowReferences.fetchCount = 0
    workflowReferences.shouldFail = false
    workflowReferences.failure = undefined
    composerQuery.data = undefined
    composerQuery.pending = undefined
    composerQuery.shouldFail = false
    vi.spyOn(console, 'log').mockImplementation(() => {})
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('should allow publish request when knowledge retrieval validation fails', async () => {
    const user = userEvent.setup()
    const { onPublish } = renderPublishBar({
      setupStore: (store) => {
        store.set(agentComposerDraftAtom, {
          ...defaultAgentSoulConfigFormState,
          knowledgeRetrievals: [
            {
              id: 'retrieval-1',
              name: 'Docs Search',
              datasetRefs: [],
            },
          ],
        })
      },
    })

    expect(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    ).toBeEnabled()
    expect(
      screen.queryByText(
        'common.errorMsg.fieldRequired:{"field":"agentV2.agentDetail.configure.knowledgeRetrieval.dialog.knowledge.label"}',
      ),
    ).not.toBeInTheDocument()

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    await waitFor(() => {
      expect(onPublish).toHaveBeenCalledTimes(1)
    })
  })

  it('should restore the selected version from view-only mode', async () => {
    const selectedVersionSnapshot = {
      ...activeConfigSnapshot,
      id: 'snapshot-2',
      version: 2,
      version_note: 'Stable version',
      created_by: 'Alice',
    }

    const onVersionRestored = vi.fn().mockResolvedValue(undefined)
    const { onExitVersions } = renderPublishBar({
      onVersionRestored,
      selectedVersionSnapshot,
    })

    expect(screen.getByText('Stable version')).toBeInTheDocument()
    expect(screen.getByText('agentV2.agentDetail.versionHistory.viewOnly')).toBeInTheDocument()
    expect(screen.getByText('formatted:1710000000 · Alice')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(
      screen.getByRole('button', { name: /agentV2.agentDetail.versionHistory.restore/ }),
    )
    expect(restoreVersionMutation).not.toHaveBeenCalled()
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: /restore/i }),
    )

    await waitFor(() => {
      expect(restoreVersionMutation).toHaveBeenCalled()
    })
    expect(restoreVersionMutation).toHaveBeenCalledExactlyOnceWith({
      params: {
        agent_id: 'agent-1',
        version_id: 'snapshot-2',
      },
    })
    await waitFor(() => expect(onVersionRestored).toHaveBeenCalled())
    expect(onVersionRestored.mock.invocationCallOrder[0]).toBeLessThan(
      onExitVersions.mock.invocationCallOrder[0]!,
    )
    expect(toastMock.success).toHaveBeenCalledWith('common.api.actionSuccess')
  })

  it('rebases the editor only after the restored composer has loaded', async () => {
    const selectedVersionSnapshot = { ...activeConfigSnapshot, id: 'snapshot-2', version: 2 }
    const onVersionRestored = vi.fn()
    const { onExitVersions } = renderPublishBar({ onVersionRestored, selectedVersionSnapshot })
    const user = userEvent.setup()
    await user.click(
      screen.getByRole('button', { name: /agentV2.agentDetail.versionHistory.restore/ }),
    )
    let releaseComposer!: () => void
    composerQuery.pending = new Promise((resolve) => {
      releaseComposer = resolve
    })
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: /restore/i }),
    )

    await waitFor(() => expect(restoreVersionMutation).toHaveBeenCalled())
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(onVersionRestored).not.toHaveBeenCalled()
    expect(onExitVersions).not.toHaveBeenCalled()

    releaseComposer()
    await waitFor(() => expect(onVersionRestored).toHaveBeenCalled())
    expect(onExitVersions).toHaveBeenCalled()
  })

  it('starts a fresh restore confirmation after leaving and re-entering version view', async () => {
    const user = userEvent.setup()
    const { rerender, rerenderPublishBar } = renderPublishBar({
      selectedVersionSnapshot: activeConfigSnapshot,
    })
    await user.click(
      screen.getByRole('button', { name: /agentV2.agentDetail.versionHistory.restore/ }),
    )
    expect(await screen.findByRole('alertdialog')).toBeInTheDocument()

    rerender(rerenderPublishBar({ selectedVersionSnapshot: null }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    rerender(
      rerenderPublishBar({
        selectedVersionSnapshot: {
          ...activeConfigSnapshot,
          id: 'snapshot-2',
          version_note: 'Version two',
        },
      }),
    )
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(restoreVersionMutation).not.toHaveBeenCalled()

    await user.click(
      screen.getByRole('button', { name: /agentV2.agentDetail.versionHistory.restore/ }),
    )
    const dialog = await screen.findByRole('alertdialog', { name: /Version two/ })
    await user.click(within(dialog).getByRole('button', { name: /restore/i }))
    await waitFor(() =>
      expect(restoreVersionMutation).toHaveBeenCalledWith({
        params: { agent_id: 'agent-1', version_id: 'snapshot-2' },
      }),
    )
  })

  it('shows the agent upgrade dialog before opening pricing on the sandbox plan', async () => {
    restoreAccess.plan = 'sandbox'
    const user = userEvent.setup()
    const { onExitVersions, onVersionRestored } = renderPublishBar({
      selectedVersionSnapshot: activeConfigSnapshot,
    })
    await user.click(
      screen.getByRole('button', { name: /agentV2.agentDetail.versionHistory.restore/ }),
    )
    const dialog = await screen.findByRole('dialog', { name: 'billing.upgrade.agentRestore.title' })
    expect(dialog).toHaveAccessibleDescription('billing.upgrade.agentRestore.description')
    expect(restoreAccess.onUrlUpdate).not.toHaveBeenCalled()
    expect(restoreVersionMutation).not.toHaveBeenCalled()
    await user.click(
      within(dialog).getByRole('button', { name: 'billing.triggerLimitModal.upgrade' }),
    )
    expect(restoreAccess.onUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({ queryString: '?pricing=open' }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(restoreVersionMutation).not.toHaveBeenCalled()
    expect(onExitVersions).not.toHaveBeenCalled()
    expect(onVersionRestored).not.toHaveBeenCalled()
  })

  it('prevents duplicate restoration and cancellation while the request is pending', async () => {
    const deferred = createDeferredPromise()
    restoreVersionMutation.mockImplementationOnce(async () => {
      await deferred.promise
      return { active_config_snapshot_id: 'snapshot-2', result: 'success' }
    })
    const user = userEvent.setup()
    const { onExitVersions } = renderPublishBar({ selectedVersionSnapshot: activeConfigSnapshot })
    await user.click(
      screen.getByRole('button', { name: /agentV2.agentDetail.versionHistory.restore/ }),
    )
    const dialog = await screen.findByRole('alertdialog')
    const confirm = within(dialog).getByRole('button', { name: /restore/i })
    await user.click(confirm)
    await waitFor(() => expect(confirm).toHaveAttribute('aria-disabled', 'true'))
    expect(within(dialog).getByRole('button', { name: /cancel/i })).toBeDisabled()
    await user.click(confirm)
    expect(restoreVersionMutation).toHaveBeenCalledTimes(1)
    expect(onExitVersions).not.toHaveBeenCalled()
    await act(async () => {
      deferred.resolve()
      await deferred.promise
    })
    await waitFor(() => expect(onExitVersions).toHaveBeenCalledTimes(1))
  })

  it('keeps the selected version open when restoration fails', async () => {
    restoreVersionMutation.mockRejectedValueOnce(new Error('Restore failed'))
    const user = userEvent.setup()
    const { onExitVersions, onVersionRestored } = renderPublishBar({
      selectedVersionSnapshot: activeConfigSnapshot,
    })
    await user.click(
      screen.getByRole('button', { name: /agentV2.agentDetail.versionHistory.restore/ }),
    )
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: /restore/i }),
    )
    await waitFor(() => expect(restoreVersionMutation).toHaveBeenCalledTimes(1))
    expect(onExitVersions).not.toHaveBeenCalled()
    expect(onVersionRestored).not.toHaveBeenCalled()
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  })

  it('should render saved time from the latest draft save timestamp', () => {
    renderPublishBar({ draftSavedAt: 1710000100000 })

    expect(
      screen.getByText(/agentV2\.agentDetail\.configure\.publishBar\.savedAt/),
    ).toBeInTheDocument()
    expect(mockFormatTimeFromNow).toHaveBeenCalledWith(1710000100000)
  })

  it('should render published state from the active snapshot and disable publish logic', async () => {
    const user = userEvent.setup()
    const { onPublish } = renderPublishBar({
      activeConfigIsPublished: true,
      activeConfigSnapshot,
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.publishBar.upToDate'),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/agentV2\.agentDetail\.configure\.publishBar\.publishedAt/),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'agentV2.agentDetail.configure.publishBar.published' }),
    ).toBeDisabled()
    expect(mockFormatTimeFromNow).toHaveBeenCalledWith(1710000000 * 1000)

    await user.click(
      screen.getByRole('button', { name: 'agentV2.agentDetail.configure.publishBar.published' }),
    )

    expect(onPublish).not.toHaveBeenCalled()
  })

  it('should fail closed while the Composer Query is unavailable', async () => {
    renderPublishBar({
      composerQueryAvailable: false,
      composerQueryFails: true,
    })

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ })).toBeDisabled()
    })
  })

  it('should fail closed when refreshing cached Composer state fails', async () => {
    renderPublishBar({
      activeConfigIsPublished: false,
      activeConfigSnapshot,
      composerQueryFails: true,
    })

    await waitFor(() => {
      expect(
        screen.getByRole('button', {
          name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
        }),
      ).toBeDisabled()
    })
  })

  it('should show unpublished state from local draft changes even when active config is published', () => {
    renderPublishBar({
      activeConfigIsPublished: true,
      activeConfigSnapshot: null,
      prompt: 'Updated system prompt',
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.publishBar.unpublishedChanges'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    ).toBeInTheDocument()
  })

  it('should initialize unpublished state when active config is not published', async () => {
    const user = userEvent.setup()
    const { onPublish } = renderPublishBar({
      activeConfigIsPublished: false,
      activeConfigSnapshot,
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.publishBar.unpublishedChanges'),
    ).toBeInTheDocument()
    expect(screen.getByText('agentV2.agentDetail.configure.publishBar.saved')).toBeInTheDocument()
    expect(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    ).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    await waitFor(() => {
      expect(onPublish).toHaveBeenCalledTimes(1)
    })
    expect(
      screen.queryByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).not.toBeInTheDocument()
  })

  it('should publish the current draft payload from the unpublished changes state', async () => {
    const user = userEvent.setup()
    const { onPublish } = renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.publishBar.unpublishedChanges'),
    ).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    await waitFor(() => {
      expect(onPublish).toHaveBeenCalledTimes(1)
    })
  })

  it('should fail closed and show feedback when workflow references cannot be loaded', async () => {
    const user = userEvent.setup()
    workflowReferences.shouldFail = true
    const { onPublish } = renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
    })

    await waitFor(() => {
      expect(workflowReferences.fetchCount).toBe(1)
    })
    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    await waitFor(() => {
      expect(toastMock.error).toHaveBeenCalledWith('common.api.actionFailed')
    })
    expect(onPublish).not.toHaveBeenCalled()
  })

  it('should show the translated reason when workflow references cannot be loaded', async () => {
    const user = userEvent.setup()
    workflowReferences.failure = createHttpError(new Response(null, { status: 503 }), {
      code: 'agent_model_not_configured',
      message: 'Server says why',
    })
    renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
    })

    await waitFor(() => {
      expect(workflowReferences.fetchCount).toBe(1)
    })
    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    await waitFor(() => {
      expect(toastMock.error).toHaveBeenCalledWith('requestErrors.code.agent_model_not_configured')
    })
  })

  it('should refresh cached workflow references before publishing', async () => {
    const user = userEvent.setup()
    const { onPublish, queryClient } = renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
    })
    const referencesQueryKey = consoleQuery.agent.byAgentId.referencingWorkflows.get.queryKey({
      input: { params: { agent_id: 'agent-1' } },
    })

    await waitFor(() => {
      expect(workflowReferences.fetchCount).toBe(1)
    })
    queryClient.setQueryDefaults(consoleQuery.agent.byAgentId.referencingWorkflows.get.key(), {
      staleTime: Infinity,
    })
    queryClient.setQueryData(referencesQueryKey, { data: [] })
    workflowReferences.data = publishedReferences

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    expect(onPublish).not.toHaveBeenCalled()
    expect(
      await screen.findByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).toBeInTheDocument()
    expect(workflowReferences.fetchCount).toBe(2)
  })

  it('should mark non-prompt draft changes as unpublished', () => {
    renderPublishBar({
      activeConfigSnapshot,
      setupStore: (store) => {
        store.set(agentComposerSavedDraftAtom, savedDraftWithFile)
        store.set(agentComposerDraftAtom, {
          ...savedDraftWithFile,
          tools: [],
        })
      },
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.publishBar.unpublishedChanges'),
    ).toBeInTheDocument()
  })

  it('should keep unpublished state after draft autosave updates the saved draft baseline', () => {
    const savedDraft = {
      ...defaultAgentSoulConfigFormState,
      prompt: 'Autosaved draft prompt',
    }

    renderPublishBar({
      activeConfigIsPublished: false,
      activeConfigSnapshot,
      setupStore: (store) => {
        store.set(agentComposerSavedDraftAtom, savedDraft)
        store.set(agentComposerDraftAtom, savedDraft)
      },
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.publishBar.unpublishedChanges'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    ).toBeInTheDocument()
  })

  it('should trust backend published state after autosave confirms the draft matches the active snapshot', () => {
    const savedDraftMatchingActiveSnapshot = {
      ...defaultAgentSoulConfigFormState,
      prompt: 'Published prompt',
    }

    renderPublishBar({
      activeConfigIsPublished: true,
      activeConfigSnapshot,
      setupStore: (store) => {
        store.set(agentComposerSavedDraftAtom, savedDraftMatchingActiveSnapshot)
        store.set(agentComposerDraftAtom, savedDraftMatchingActiveSnapshot)
      },
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.publishBar.upToDate'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'agentV2.agentDetail.configure.publishBar.published' }),
    ).toBeDisabled()
    expect(
      screen.queryByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    ).not.toBeInTheDocument()
  })

  it('should expand affected workflow details above the publish toolbar when clicking a publishable agent in use', async () => {
    const user = userEvent.setup()
    const { onPublish } = renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
      usedByAppReferences: publishedReferences,
    })

    expect(
      screen.queryByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).not.toBeInTheDocument()
    await waitFor(() => {
      expect(workflowReferences.fetchCount).toBe(1)
    })

    const publishButton = screen.getByRole('button', {
      name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
    })
    await user.click(publishButton)

    expect(onPublish).not.toHaveBeenCalled()
    const impactDetails = await screen.findByRole('region', {
      name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
    })
    expect(impactDetails).toBeInTheDocument()
    expect(workflowReferences.fetchCount).toBe(2)
    expect(
      screen.getAllByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    ).toHaveLength(1)
    expect(
      screen.getByRole('button', { name: 'agentV2.agentDetail.configure.publishImpact.cancel' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/agentV2\.agentDetail\.configure\.publishImpact\.title/),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/agentV2\.agentDetail\.configure\.publishImpact\.descriptionPrefix/),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/agentV2\.agentDetail\.configure\.publishImpact\.workflowCount/),
    ).toBeInTheDocument()
    expect(screen.getByText('Python bug fixer')).toBeInTheDocument()
    expect(screen.getByText('Translation Workflow')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Python bug fixer/ })).toHaveAttribute(
      'target',
      '_blank',
    )
    expect(screen.getByRole('link', { name: /Python bug fixer/ })).toHaveAttribute(
      'rel',
      'noopener noreferrer',
    )
    expect(within(impactDetails).getAllByText('just now')).toHaveLength(2)
  })

  it('should publish from the fixed toolbar action after affected workflow details expand', async () => {
    const user = userEvent.setup()
    const publishDeferred = createDeferredPromise()
    const onPublish = vi.fn<PublishHandler>()
    const { store, rerender, rerenderPublishBar } = renderPublishBar({
      activeConfigSnapshot,
      onPublish,
      prompt: 'Updated system prompt',
      usedByAppReferences: publishedReferences,
    })
    onPublish.mockImplementation(async () => {
      const draft = store.get(agentComposerDraftAtom)
      await publishDeferred.promise
      return { kind: 'update', draft }
    })

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )
    expect(
      await screen.findByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    expect(onPublish).toHaveBeenCalledTimes(1)
    expect(
      screen.getByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).toBeInTheDocument()
    rerender(rerenderPublishBar({ isPublishing: true }))
    expect(
      await screen.findByRole('button', {
        name: 'agentV2.agentDetail.configure.publishBar.publishing',
      }),
    ).toHaveAttribute('aria-disabled', 'true')

    await act(async () => {
      publishDeferred.resolve()
      await publishDeferred.promise
    })

    await waitFor(() => {
      expect(
        screen.queryByRole('region', {
          name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
        }),
      ).not.toBeInTheDocument()
    })
  })

  it('should keep impact confirmation open without leaking a rejected publish command', async () => {
    const user = userEvent.setup()
    const onPublish = vi.fn<PublishHandler>(() => Promise.reject(new Error('publish failed')))
    renderPublishBar({
      activeConfigSnapshot,
      onPublish,
      prompt: 'Updated system prompt',
      usedByAppReferences: publishedReferences,
    })

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )
    expect(
      await screen.findByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )

    await waitFor(() => {
      expect(onPublish).toHaveBeenCalledTimes(1)
    })
    expect(
      screen.getByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).toBeInTheDocument()
  })

  it('should collapse affected workflow details from the expanded footer cancel action', async () => {
    const user = userEvent.setup()
    const { onPublish } = renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
      usedByAppReferences: publishedReferences,
    })

    await user.click(
      screen.getByRole('button', {
        name: /agentV2\.agentDetail\.configure\.publishBar\.publishUpdate/,
      }),
    )
    expect(
      await screen.findByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', { name: 'agentV2.agentDetail.configure.publishImpact.cancel' }),
    )

    await waitFor(() => {
      expect(
        screen.queryByRole('region', {
          name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
        }),
      ).not.toBeInTheDocument()
    })
    expect(onPublish).not.toHaveBeenCalled()
  })

  it('should show affected workflow details from the publish shortcut before publishing', async () => {
    const { onPublish } = renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
      usedByAppReferences: publishedReferences,
    })

    await act(async () => {
      fireEvent.keyDown(document.body, { key: 'P', code: 'KeyP', ctrlKey: true, shiftKey: true })
      fireEvent.keyUp(document.body, { key: 'P', code: 'KeyP', ctrlKey: true, shiftKey: true })
    })

    expect(onPublish).not.toHaveBeenCalled()
    expect(
      await screen.findByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).toBeInTheDocument()

    await act(async () => {
      fireEvent.keyDown(document.body, { key: 'P', code: 'KeyP', ctrlKey: true, shiftKey: true })
      fireEvent.keyUp(document.body, { key: 'P', code: 'KeyP', ctrlKey: true, shiftKey: true })
    })

    expect(onPublish).toHaveBeenCalledTimes(1)
  })

  it('should publish directly from the publish shortcut when no workflows reference the agent', async () => {
    const { onPublish } = renderPublishBar({
      activeConfigSnapshot,
      prompt: 'Updated system prompt',
    })

    await act(async () => {
      fireEvent.keyDown(document.body, { key: 'P', code: 'KeyP', ctrlKey: true, shiftKey: true })
      fireEvent.keyUp(document.body, { key: 'P', code: 'KeyP', ctrlKey: true, shiftKey: true })
    })

    expect(
      screen.queryByRole('region', {
        name: /agentV2\.agentDetail\.configure\.publishImpact\.title/,
      }),
    ).not.toBeInTheDocument()
    expect(onPublish).toHaveBeenCalledTimes(1)
  })
  describe('publish success guidance', () => {
    const successKey = 'agentV2.agentDetail.configure.publishSuccess.'
    const readyAgent = {
      access_ready: true,
      enable_site: true,
      site: createAppSiteFixture({
        access_token: 'published-token',
        app_base_url: 'https://apps.example.test',
      }),
    }

    it.each([
      ['first', 'firstTitle'],
      ['update', 'updateTitle'],
    ] as const)(
      'uses the publication result even when cached availability disagrees (%s)',
      async (kind, title) => {
        const user = userEvent.setup()
        const view = renderPublishBar({ agent: { ...readyAgent, access_ready: kind === 'first' } })
        view.onPublish.mockImplementation(async () => {
          agentDetail.data = readyAgent
          view.queryClient.setQueryData(
            consoleQuery.agent.byAgentId.get.queryOptions({
              input: { params: { agent_id: 'agent-1' } },
            }).queryKey,
            createAgentFixture(readyAgent),
          )
          return { kind, draft: view.store.get(agentComposerDraftAtom) }
        })
        expect(screen.queryByText(successKey + title, { selector: 'p' })).not.toBeInTheDocument()
        await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
        expect(await screen.findByText(successKey + title, { selector: 'p' })).toBeVisible()
        const link = screen.getByRole('link', { name: `${successKey}openWebApp` })
        expect(link).toHaveAttribute('href', 'https://apps.example.test/agent/published-token')
        expect(link).toHaveAttribute('target', '_blank')
        expect(screen.getByRole('link', { name: `${successKey}accessMethods` })).toHaveAttribute(
          'href',
          '/agents/agent-1/access',
        )
      },
    )

    async function publishAndTriggerGuidanceAction(
      user: ReturnType<typeof userEvent.setup>,
      action: 'dismiss' | 'openWebApp' | 'accessMethods',
    ) {
      renderPublishBar({ agent: readyAgent })
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      await screen.findByText(`${successKey}updateTitle`, { selector: 'p' })
      const bar = document.activeElement as HTMLElement
      expect(bar).toContainElement(screen.getByText(`${successKey}updateTitle`, { selector: 'p' }))
      const focus = vi.spyOn(bar, 'focus')
      const control = screen.getByRole(action === 'dismiss' ? 'button' : 'link', {
        name: successKey + action,
      })
      // Navigation is verified in Chrome; this test exercises the guidance lifetime.
      if (action !== 'dismiss') control.addEventListener('click', (event) => event.preventDefault())
      await user.click(control)
      return { bar, focus }
    }

    async function expectGuidanceConsumedAndRepublishable(
      user: ReturnType<typeof userEvent.setup>,
    ) {
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ })).toBeVisible()
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      expect(await screen.findByText(`${successKey}updateTitle`, { selector: 'p' })).toBeVisible()
    }

    it.each(['dismiss', 'openWebApp'] as const)(
      'consumes the guidance after %s, refocuses the bar, and allows the next publication to show it again',
      async (action) => {
        const user = userEvent.setup()
        const { bar, focus } = await publishAndTriggerGuidanceAction(user, action)
        expect(bar).toHaveFocus()
        expect(focus).toHaveBeenCalledWith({ preventScroll: true })
        focus.mockRestore()
        await expectGuidanceConsumedAndRepublishable(user)
      },
    )

    it('consumes the guidance after accessMethods without refocusing the bar and allows the next publication to show it again', async () => {
      const user = userEvent.setup()
      const { focus } = await publishAndTriggerGuidanceAction(user, 'accessMethods')
      expect(focus).not.toHaveBeenCalled()
      focus.mockRestore()
      await expectGuidanceConsumedAndRepublishable(user)
    })

    it('does not steal focus moved outside the bar while publishing', async () => {
      const user = userEvent.setup()
      const deferred = createDeferredPromise()
      const onPublish = vi.fn<PublishHandler>()
      const { store } = renderPublishBar({ agent: readyAgent, onPublish })
      render(<input aria-label="Other editor" />)
      onPublish.mockImplementation(async () => {
        const draft = store.get(agentComposerDraftAtom)
        await deferred.promise
        return { kind: 'update', draft }
      })
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      await waitFor(() => expect(onPublish).toHaveBeenCalledOnce())
      const editor = screen.getByRole('textbox', { name: 'Other editor' })
      await user.click(editor)
      await act(async () => {
        deferred.resolve()
        await deferred.promise
      })
      expect(await screen.findByText(`${successKey}updateTitle`, { selector: 'p' })).toBeVisible()
      expect(editor).toHaveFocus()
    })

    it('does not reopen after an edit is autosaved or undone', async () => {
      const user = userEvent.setup()
      const { store } = renderPublishBar({ agent: readyAgent })
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      await screen.findByText(`${successKey}updateTitle`, { selector: 'p' })
      const publishedDraft = store.get(agentComposerDraftAtom)
      act(() => {
        store.set(agentComposerPromptAtom, 'New edit')
      })
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
      expect(
        screen.getByText('agentV2.agentDetail.configure.publishBar.unpublishedChanges'),
      ).toBeVisible()
      act(() => {
        store.set(agentComposerSavedDraftAtom, store.get(agentComposerDraftAtom))
      })
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
      act(() => store.set(agentComposerDraftAtom, publishedDraft))
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
    })

    it('does not show success when publishing is blocked by validation', async () => {
      const user = userEvent.setup()
      const onPublish = vi.fn<PublishHandler>().mockResolvedValue(false)
      renderPublishBar({ agent: readyAgent, onPublish })
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      await waitFor(() => expect(onPublish).toHaveBeenCalledOnce())
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
    })

    it('ignores repeated publication requests while the first request is pending', async () => {
      const user = userEvent.setup()
      const deferred = createDeferredPromise()
      const onPublish = vi.fn<PublishHandler>()
      const { store } = renderPublishBar({ agent: readyAgent, onPublish })
      onPublish.mockImplementation(async () => {
        const draft = store.get(agentComposerDraftAtom)
        await deferred.promise
        return { kind: 'update', draft }
      })
      const publishButton = screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ })
      await user.dblClick(publishButton)
      await waitFor(() => expect(onPublish).toHaveBeenCalledOnce())
      await act(async () => {
        deferred.resolve()
        await deferred.promise
      })

      expect(await screen.findByText(`${successKey}updateTitle`, { selector: 'p' })).toBeVisible()
      expect(onPublish).toHaveBeenCalledOnce()
    })

    it('does not show stale success over edits made during publication', async () => {
      const user = userEvent.setup()
      const deferred = createDeferredPromise()
      const onPublish = vi.fn<PublishHandler>()
      const { store } = renderPublishBar({ agent: readyAgent, onPublish })
      onPublish.mockImplementation(async () => {
        const draft = store.get(agentComposerDraftAtom)
        await deferred.promise
        return { kind: 'update', draft }
      })
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      await waitFor(() => expect(onPublish).toHaveBeenCalledOnce())
      act(() => {
        store.set(agentComposerPromptAtom, 'Edited while publishing')
      })

      await act(async () => {
        deferred.resolve()
        await deferred.promise
      })
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
      expect(
        screen.getByText('agentV2.agentDetail.configure.publishBar.unpublishedChanges'),
      ).toBeVisible()
    })

    it.each([
      { ...readyAgent, enable_site: false },
      { ...readyAgent, access_ready: false },
      { ...readyAgent, site: null },
    ])('retains only access methods when the Web App cannot open (%j)', async (agent) => {
      const user = userEvent.setup()
      renderPublishBar({ agent })
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      expect(await screen.findByRole('link', { name: `${successKey}accessMethods` })).toBeVisible()
      expect(
        screen.queryByRole('link', { name: `${successKey}openWebApp` }),
      ).not.toBeInTheDocument()
      expect(screen.getByText(`${successKey}accessDescription`)).toBeVisible()
    })

    it('does not show guidance just because an existing version is published', () => {
      renderPublishBar({ agent: readyAgent, activeConfigIsPublished: true, activeConfigSnapshot })
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
      expect(screen.getByText('agentV2.agentDetail.configure.publishBar.upToDate')).toBeVisible()
    })

    it('clears guidance when entering version history', async () => {
      const user = userEvent.setup()
      const { rerender, rerenderPublishBar } = renderPublishBar({ agent: readyAgent })
      await user.click(screen.getByRole('button', { name: /agentV2\.agentDetail\.publish/ }))
      await screen.findByText(`${successKey}updateTitle`, { selector: 'p' })
      rerender(rerenderPublishBar({ selectedVersionSnapshot: activeConfigSnapshot }))
      rerender(rerenderPublishBar({ selectedVersionSnapshot: null }))
      expect(
        screen.queryByText(`${successKey}updateTitle`, { selector: 'p' }),
      ).not.toBeInTheDocument()
    })
  })
})
