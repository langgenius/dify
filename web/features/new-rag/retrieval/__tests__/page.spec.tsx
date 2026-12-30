import type {
  KnowledgeFsProductPermission,
  KnowledgeFsSettingsResponse,
} from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { act, waitFor as rtlWaitFor, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createKnowledgeSpaceFixture, KnowledgeSpaceTestProvider } from '@/test/knowledge-space'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { createQueryTestWrapper } from '@/test/query-state-testing'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import { RetrievalTestPage } from '../page'

const navigation = createTestNavigation({ url: '/datasets/new/space-1/retrieval' })
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const apiMock = vi.hoisted(() => ({
  cancelResearch: vi.fn(),
  createBadCase: vi.fn(),
  createGolden: vi.fn(),
  createResearch: vi.fn(),
  planResearch: vi.fn(),
  readinessRefetch: vi.fn(),
  resolveDocumentReference: vi.fn(),
  partials: [] as Array<Record<string, unknown>>,
  queryAdmission: vi.fn(),
  refetchPartials: vi.fn(),
  refetchTasks: vi.fn(),
  refetchTraces: vi.fn(),
  researchTasks: [] as Array<Record<string, unknown>>,
  streamCapability: vi.fn(),
  streamQuery: vi.fn(),
  streamResearchEvents: vi.fn(),
  uploadFile: vi.fn(),
  evidence: undefined as Record<string, unknown> | undefined,
  evidenceError: false,
  evidenceFetchNextPageError: false,
  fetchNextEvidence: vi.fn(),
  fetchNextPartials: vi.fn(),
  fetchNextTasks: vi.fn(),
  fetchNextTraces: vi.fn(),
  getTraceEvidence: vi.fn(),
  matchEvidence: vi.fn(),
  researchDetail: undefined as Record<string, unknown> | undefined,
  researchDetailError: false,
  researchDetailPending: false,
  refetchResearchDetail: vi.fn(),
  researchHasNextPage: false,
  evidenceHasNextPage: false,
  partialsHasNextPage: false,
  partialsError: false,
  partialsFetchNextPageError: false,
  refetchEvidence: vi.fn(),
  traceDetail: undefined as Record<string, unknown> | undefined,
  tracesHasNextPage: false,
  traces: [] as Array<Record<string, unknown>>,
  readiness: {
    active_profile_available: true,
    active_profile_revisions: { embedding: 1, retrieval: 1 },
    capabilities: {
      deep: true,
      index: true,
      ingest: true,
      query: true,
      research: true,
      source_sync: true,
    },
    configuration_state: 'active',
    embedding: null,
    issues: [],
    retrieval: null,
    revision: 1,
  } as KnowledgeFsSettingsResponse,
}))
const knowledgeSpacePermissionState = vi.hoisted(() => ({
  keys: ['knowledge_space_edit', 'knowledge_space_query'] as KnowledgeFsProductPermission[],
}))

vi.mock('../services/knowledge-query-events', () => ({
  streamKnowledgeQuery: apiMock.streamQuery,
}))

vi.mock('../services/research-task-events', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/research-task-events')>()),
  streamResearchTaskEvents: apiMock.streamResearchEvents,
}))

// Server-side behavior behind real Query observers: a repeated first-page read is a refetch, and a
// cursor read is the next page, so the existing refetch/fetchNext spies keep their meaning.
const server = vi.hoisted(() => ({ activity: 0, inflight: 0, reads: new Map<string, number>() }))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { createConsoleQuery } = await import('@/service/console/query-policies')
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  const forever = () => new Promise<never>(() => {})
  const unavailable = () => Promise.reject(new Error('unavailable'))
  const track = async <T,>(read: () => Promise<T>) => {
    server.activity += 1
    server.inflight += 1
    try {
      return await read()
    } finally {
      server.inflight -= 1
      server.activity += 1
    }
  }
  const firstRead = (resource: string) => {
    const reads = server.reads.get(resource) ?? 0
    server.reads.set(resource, reads + 1)
    return reads === 0
  }
  const page = <T,>(data: T[], hasNextPage: boolean) => ({
    data,
    next_cursor: hasNextPage ? 'next' : null,
  })
  const list =
    (
      resource: string,
      options: {
        error?: () => boolean
        firstPage: () => Record<string, unknown>
        hasNextPage?: () => boolean
        nextPage: () => Promise<unknown>
        nextPageError?: () => boolean
        refetch?: () => Promise<unknown>
      },
    ) =>
    (input: { query?: { cursor?: string } }) =>
      track(async () => {
        if (input.query?.cursor) {
          await options.nextPage()
          if (options.nextPageError?.()) throw new Error('next page unavailable')
          return { data: [], next_cursor: null }
        }
        if (!firstRead(resource)) await options.refetch?.()
        if (options.error?.()) throw new Error(`${resource} unavailable`)
        const current = options.firstPage()
        return options.hasNextPage?.() && !current.next_cursor
          ? { ...current, next_cursor: 'next' }
          : current
      })
  const space = 'knowledgeFs.spaces.byControlSpaceId'
  const consoleClient = withConsoleClientResponses(actual.consoleClient, {
    'files.upload.post': apiMock.uploadFile,
    'knowledgeFs.tasks.byTaskId.streamCapability.post': apiMock.streamCapability,
    [`${space}.documentReferences.resolve.get`]: apiMock.resolveDocumentReference,
    [`${space}.goldenQuestions.post`]: (input: never) => apiMock.createGolden(input),
    [`${space}.quality.badCases.post`]: apiMock.createBadCase,
    [`${space}.metadata.get`]: () =>
      page(
        [
          {
            count: 1,
            id: 'priority-id',
            name: 'priority',
            type: 'number',
            row_version: 1,
            created_at: '2026-07-01T00:00:00Z',
            updated_at: '2026-07-01T00:00:00Z',
          },
        ],
        false,
      ),
    [`${space}.queries.admission.post`]: apiMock.queryAdmission,
    [`${space}.researchTasks.byTaskId.delete`]: apiMock.cancelResearch,
    [`${space}.researchTasks.plan.post`]: apiMock.planResearch,
    [`${space}.researchTasks.post`]: apiMock.createResearch,
    [`${space}.traces.byTraceId.evidence.get`]: apiMock.getTraceEvidence,
  })
  return {
    ...actual,
    consoleClient,
    consoleQuery: withConsoleResponses(createConsoleQuery(consoleClient), {
      [`${space}.goldenQuestions.evidenceMatches.post`]: apiMock.matchEvidence,
      [`${space}.researchTasks.byTaskId.get`]: (input: { params: { task_id: string } }) => {
        const detail = () =>
          apiMock.researchDetail ??
          apiMock.researchTasks.find((task) => task.id === input.params.task_id)
        if (apiMock.researchDetailPending) return forever()
        if (!apiMock.researchDetailError && !detail()) return forever()
        return track(async () => {
          if (!firstRead('research-detail')) await apiMock.refetchResearchDetail()
          if (apiMock.researchDetailError) return unavailable()
          return detail()
        })
      },
      [`${space}.researchTasks.byTaskId.partials.get`]: list('partials', {
        error: () => apiMock.partialsError,
        firstPage: () => page(apiMock.partials, false),
        hasNextPage: () => apiMock.partialsHasNextPage,
        nextPage: () => apiMock.fetchNextPartials(),
        nextPageError: () => apiMock.partialsFetchNextPageError,
        refetch: () => apiMock.refetchPartials(),
      }),
      [`${space}.researchTasks.get`]: list('tasks', {
        firstPage: () => page(apiMock.researchTasks, false),
        hasNextPage: () => apiMock.researchHasNextPage,
        nextPage: () => apiMock.fetchNextTasks(),
        refetch: () => apiMock.refetchTasks(),
      }),
      [`${space}.settings.get`]: () =>
        track(async () => {
          if (!firstRead('settings')) await apiMock.readinessRefetch()
          return apiMock.readiness
        }),
      [`${space}.traces.byTraceId.evidence.get`]: list('evidence', {
        error: () => apiMock.evidenceError,
        firstPage: () => apiMock.evidence ?? { data: [], next_cursor: null, truncated: false },
        hasNextPage: () => apiMock.evidenceHasNextPage,
        nextPage: () => apiMock.fetchNextEvidence(),
        nextPageError: () => apiMock.evidenceFetchNextPageError,
        refetch: () => apiMock.refetchEvidence(),
      }),
      [`${space}.traces.byTraceId.get`]: (input: { params: { trace_id: string } }) => {
        const detail =
          apiMock.traceDetail ?? apiMock.traces.find((trace) => trace.id === input.params.trace_id)
        return detail ? track(async () => detail) : forever()
      },
      [`${space}.traces.get`]: list('traces', {
        firstPage: () => page(apiMock.traces, false),
        hasNextPage: () => apiMock.tracesHasNextPage,
        nextPage: () => apiMock.fetchNextTraces(),
        refetch: () => apiMock.refetchTraces(),
      }),
    }),
  }
})

let currentQueryClient: QueryClient | undefined

type SpaceListOperation = {
  infiniteOptions: (options: {
    getNextPageParam: () => undefined
    initialPageParam: null
    input: () => { params: { control_space_id: string } }
  }) => { queryKey: readonly unknown[] }
}

/** Seeds the first page of a space-scoped list that another page keeps mounted. */
function seedInfiniteList(queryClient: QueryClient, operation: SpaceListOperation) {
  const { queryKey } = operation.infiniteOptions({
    getNextPageParam: () => undefined,
    initialPageParam: null,
    input: () => ({ params: { control_space_id: 'space-1' } }),
  })
  queryClient.setQueryData(queryKey, { pageParams: [null], pages: [] })
  return queryKey
}

const waitFor: typeof rtlWaitFor = (callback, options) =>
  rtlWaitFor(callback, vi.isFakeTimers() ? options : { interval: 1, ...options })

/** Waits until no request is in flight, including requests that depend on earlier responses. */
async function settle() {
  for (
    let turns = 0, quiet = 0, lastActivity = server.activity;
    turns < 400 && quiet < 2;
    turns += 1
  ) {
    if (vi.isFakeTimers()) await act(() => vi.advanceTimersByTimeAsync(0))
    else await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
    if (server.activity === lastActivity) {
      quiet += 1
    } else {
      lastActivity = server.activity
      quiet = 0
    }
  }
}

/** Lets mounted queries observe the current server state, as a background refetch would. */
async function refetchQueries() {
  // Requests the test deliberately leaves pending never settle, so do not await the refetch itself.
  act(() => {
    void currentQueryClient!.invalidateQueries({ queryKey: consoleQuery.knowledgeFs.spaces.key() })
  })
}

// Like the app, refresh a mutation's domain after it succeeds. Mirror the app's cache-level
// error toasts for specs that count the failure's messages.
function createPageQueryClient(errorToasts: boolean) {
  const invalidation = createMutationInvalidation()
  return createConsoleQueryClient({
    invalidation,
    ...(errorToasts && {
      caches: createErrorToastCaches({ onMutationSuccess: invalidation.onMutationSuccess }),
    }),
  })
}

async function renderPage({
  errorToasts = false,
  searchParams = '',
}: { errorToasts?: boolean; searchParams?: string } = {}) {
  const { onUrlUpdate, wrapper: QueryWrapper } = createQueryTestWrapper({ searchParams })
  const view = renderWithConsoleQuery(
    <QueryWrapper>
      <KnowledgeSpaceTestProvider
        space={createKnowledgeSpaceFixture({
          permission_keys: knowledgeSpacePermissionState.keys,
        })}
      >
        <RetrievalTestPage knowledgeSpaceId="space-1" />
      </KnowledgeSpaceTestProvider>
    </QueryWrapper>,
    { queryClient: createPageQueryClient(errorToasts) },
  )
  currentQueryClient = view.queryClient
  await settle()
  return { ...view, onUrlUpdate }
}

describe('RetrievalTestPage', () => {
  beforeEach(() => {
    server.reads.clear()
    server.inflight = 0
    knowledgeSpacePermissionState.keys = ['knowledge_space_edit', 'knowledge_space_query']
    apiMock.planResearch.mockResolvedValue({
      budget: { budget_usd: 1, exceeds_budget: false },
      estimates: {},
      knowledge_space_id: 'space-1',
      query: 'Compare the refund policies',
      retrieval_plan: { top_k: 8 },
      steps: [],
      strategy_version: 'research-dry-run-planner-v1',
    })
    apiMock.readiness = {
      active_profile_available: true,
      active_profile_revisions: { embedding: 1, retrieval: 1 },
      capabilities: {
        deep: true,
        index: true,
        ingest: true,
        query: true,
        research: true,
        source_sync: true,
      },
      configuration_state: 'active',
      embedding: null,
      issues: [],
      retrieval: null,
      revision: 1,
    }
    apiMock.readinessRefetch.mockImplementation(async () => ({
      data: apiMock.readiness,
      isError: false,
    }))
    apiMock.createResearch.mockResolvedValue({
      cost: {},
      created_at: 1_800_000_000,
      id: 'research-1',
      knowledge_space_id: 'space-1',
      metadata: {},
      query: 'Compare the refund policies',
      stage: 'queued',
      updated_at: 1_800_000_000,
    })
    apiMock.refetchTasks.mockResolvedValue(undefined)
    apiMock.refetchTraces.mockResolvedValue(undefined)
    apiMock.researchTasks = []
    apiMock.partials = []
    apiMock.traces = []
    apiMock.traceDetail = undefined
    apiMock.researchDetail = undefined
    apiMock.researchDetailError = false
    apiMock.researchDetailPending = false
    apiMock.researchHasNextPage = false
    apiMock.evidenceError = false
    apiMock.evidenceFetchNextPageError = false
    apiMock.evidenceHasNextPage = false
    apiMock.partialsError = false
    apiMock.partialsFetchNextPageError = false
    apiMock.partialsHasNextPage = false
    apiMock.tracesHasNextPage = false
    apiMock.streamCapability.mockResolvedValue({
      expires_at: '2026-07-31T10:30:00.000Z',
      operation_id: 'streamResearchTask',
      token: 'capability-token',
      url: 'https://knowledge.example.test/research/events',
    })
    apiMock.streamQuery.mockResolvedValue(undefined)
    apiMock.streamResearchEvents.mockResolvedValue({
      reconnect: false,
      terminal: false,
    })
    apiMock.uploadFile.mockResolvedValue({ id: 'upload-image-1' })
    apiMock.queryAdmission.mockResolvedValue({})
    apiMock.createBadCase.mockResolvedValue({ id: 'bad-case-1' })
    apiMock.createGolden.mockResolvedValue({ id: 'golden-1' })
    apiMock.evidence = undefined
    apiMock.getTraceEvidence.mockResolvedValue({ data: [] })
    apiMock.resolveDocumentReference.mockResolvedValue({
      document_id: 'document-1',
      revision: 1,
    })
    apiMock.matchEvidence.mockResolvedValue({ candidates: [], evidence: '', matched: false })
    apiMock.partials = []
    apiMock.traceDetail = undefined
    apiMock.traces = []
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  // spec: knowledge-retrieval/apply-and-clear-a-metadata-condition
  it('applies a numeric metadata filter to Deep and enables Research after clearing it', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()
    const filter = () => screen.getByRole('button', { name: /metadata.title/ })
    const run = () => screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' })
    const research = () =>
      screen.getByRole('radio', { name: 'knowledgeSpace.settings.retrievalMode.research' })
    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'policy',
    )
    await user.click(filter())
    await user.click(await screen.findByRole('button', { name: /metadata.panel.add/ }))
    await user.click(await screen.findByRole('menuitem', { name: /priority/ }))
    const confirm = screen.getByRole('button', { name: 'common.operation.confirm' })
    await user.click(confirm)
    expect(screen.getByRole('alert')).toHaveTextContent('common.errorMsg.fieldRequired')
    await user.type(screen.getByRole('spinbutton', { name: 'priority' }), '0')
    await user.click(confirm)
    await user.click(
      screen.getByRole('radio', { name: 'knowledgeSpace.settings.retrievalMode.deep' }),
    )
    expect(research()).toBeDisabled()
    await user.click(filter())
    await user.type(screen.getByRole('spinbutton', { name: 'priority' }), '9')
    await user.keyboard('{Escape}')
    await user.click(run())
    await waitFor(() =>
      expect(apiMock.queryAdmission).toHaveBeenCalledWith({
        body: {
          query: 'policy',
          mode: 'deep',
          filters: {
            customMetadata: {
              logicalOperator: 'and',
              conditions: [
                { name: 'priority', fieldType: 'number', comparisonOperator: '=', value: 0 },
              ],
            },
          },
        },
        params: { control_space_id: 'space-1' },
      }),
    )
    await user.click(filter())
    await user.click(await screen.findByRole('button', { name: 'common.operation.clear' }))
    expect(research()).toBeEnabled()
    await user.click(run())
    await waitFor(() =>
      expect(apiMock.queryAdmission).toHaveBeenLastCalledWith({
        body: { query: 'policy', mode: 'deep' },
        params: { control_space_id: 'space-1' },
      }),
    )
    await user.click(research())
    expect(screen.queryByRole('button', { name: /metadata.title/ })).not.toBeInTheDocument()
  })

  // spec: knowledge-retrieval/start-a-research-task
  it('starts research from the segmented composer with the planned budget', async () => {
    const user = userEvent.setup({ delay: null })
    await renderPage()

    expect(
      screen.getByRole('heading', { name: 'knowledgeSpace.retrievalTest.title' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radiogroup', {
        name: 'knowledgeSpace.settings.retrievalModeLabel',
      }),
    ).toBeInTheDocument()
    expect(screen.getByText('knowledgeRetrieval.retrievalTest.emptyTitle')).toBeInTheDocument()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Compare the refund policies',
    )
    await user.click(
      screen.getByRole('radio', {
        name: 'knowledgeSpace.settings.retrievalMode.research',
      }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    await waitFor(() =>
      expect(apiMock.planResearch).toHaveBeenCalledWith({
        body: { mode: 'research', query: 'Compare the refund policies' },
        params: { control_space_id: 'space-1' },
      }),
    )
    expect(apiMock.createResearch).toHaveBeenCalledWith(
      {
        body: {
          budgetUsd: 1,
          mode: 'research',
          query: 'Compare the refund policies',
          topK: 8,
        },
        params: { control_space_id: 'space-1' },
      },
      { context: expect.any(Object) },
    )
  })

  // spec: knowledge-retrieval/run-an-image-only-query
  it('uploads a query image and sends an image-only retrieval request', async () => {
    const createObjectUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:query-image')
    const revokeObjectUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    const user = userEvent.setup({ delay: null })
    const rendered = await renderPage()

    await user.upload(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.addImages'),
      new File(['diagram'], 'diagram.png', { type: 'image/png' }),
    )
    expect(await screen.findByRole('img', { name: 'diagram.png' })).toHaveAttribute(
      'src',
      'blob:query-image',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    await waitFor(() =>
      expect(apiMock.queryAdmission).toHaveBeenCalledWith({
        body: {
          mode: 'fast',
          query: '',
          queryImages: [{ uploadFileId: 'upload-image-1' }],
        },
        params: { control_space_id: 'space-1' },
      }),
    )
    rendered.unmount()
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:query-image')
    createObjectUrl.mockRestore()
    revokeObjectUrl.mockRestore()
  })

  // spec: knowledge-retrieval/models-are-not-ready-for-the-selected-mode
  it.each([
    { capability: 'query', mode: 'fast' },
    { capability: 'deep', mode: 'deep' },
    { capability: 'research', mode: 'research' },
  ] as const)(
    'blocks $mode before admission or task planning when $capability is unavailable',
    async ({ capability, mode }) => {
      apiMock.readiness = {
        ...apiMock.readiness,
        active_profile_available: false,
        capabilities: { ...apiMock.readiness.capabilities, [capability]: false },
        configuration_state: 'pending-validation',
        issues: [],
      }
      const user = userEvent.setup({ delay: null })
      await renderPage()

      await user.type(
        screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
        'Blocked query',
      )
      if (mode !== 'fast')
        await user.click(
          screen.getByRole('radio', {
            name: `knowledgeSpace.settings.retrievalMode.${mode}`,
          }),
        )
      await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

      expect(apiMock.queryAdmission).not.toHaveBeenCalled()
      expect(apiMock.planResearch).not.toHaveBeenCalled()
      expect(apiMock.createResearch).not.toHaveBeenCalled()
      const dialog = screen.getByRole('dialog', {
        name: 'knowledgeSpace.overview.attention.modelReadiness.pendingTitle',
      })
      expect(dialog).toHaveTextContent(
        'knowledgeSpace.overview.attention.modelReadiness.pendingDescription',
      )
      expect(dialog).not.toHaveTextContent(
        'knowledgeSpace.overview.attention.modelReadiness.profilesMissing',
      )
      expect(dialog).not.toHaveTextContent('datasetSettings.form.embeddingModel')
      expect(dialog).not.toHaveTextContent('modelProvider.modelProvider.systemReasoningModel.key')
      expect(dialog).not.toHaveTextContent('modelProvider.modelProvider.rerankModel.key')
    },
  )

  // spec: knowledge-retrieval/member-without-query-permission
  it('keeps retrieval history read-only without knowledge_space_query', async () => {
    knowledgeSpacePermissionState.keys = ['knowledge_space_read']
    apiMock.traces = [
      {
        completed: false,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-read-only',
        mode: 'fast',
        profile: {},
        query: 'Previously run query',
        scores: {},
        stages: [{ name: 'query.generate', status: 'error' }],
      },
    ]

    await renderPage({ searchParams: '?trace=trace-read-only&retest=trace-read-only' })

    expect(screen.getByText('knowledgeSpace.permissionRestricted')).toBeInTheDocument()
    expect(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
    ).toBeDisabled()
    expect(
      screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }),
    ).toBeDisabled()
    expect((await screen.findAllByText('Previously run query')).length).toBeGreaterThan(0)
    expect(
      screen.queryByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }),
    ).not.toBeInTheDocument()
    await waitFor(() => expect(apiMock.queryAdmission).not.toHaveBeenCalled())
    expect(apiMock.planResearch).not.toHaveBeenCalled()
    expect(apiMock.createResearch).not.toHaveBeenCalled()
  })

  it('does not change the shared URL when an old page finishes creating research', async () => {
    const task = { id: 'late-research', stage: 'queued' }
    let resolveTask: ((value: typeof task) => void) | undefined
    const pendingTask = new Promise<typeof task>((resolve) => {
      resolveTask = resolve
    })
    apiMock.createResearch.mockReturnValueOnce(pendingTask)
    const user = userEvent.setup({ delay: null })
    const rendered = await renderPage()
    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Research before leaving',
    )
    await user.click(
      screen.getByRole('radio', { name: 'knowledgeSpace.settings.retrievalMode.research' }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))
    await waitFor(() => expect(apiMock.createResearch).toHaveBeenCalledOnce())
    // Keep the layout/provider alive while the old page goes away.
    rendered.rerender(<p>Another page</p>)
    await act(async () => {
      resolveTask?.(task)
      await pendingTask
    })
    expect(rendered.onUrlUpdate).not.toHaveBeenCalled()
    expect(apiMock.refetchTasks).not.toHaveBeenCalled()
    expect(screen.getByText('Another page')).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/run-is-triggered-twice-while-the-task-is-being-created
  it('admits only one research task while the first Run request is pending', async () => {
    let resolvePlan: ((value: Awaited<ReturnType<typeof apiMock.planResearch>>) => void) | undefined
    const pendingPlan = new Promise<Awaited<ReturnType<typeof apiMock.planResearch>>>((resolve) => {
      resolvePlan = resolve
    })
    apiMock.planResearch.mockReturnValueOnce(pendingPlan)
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Compare the refund policies',
    )
    await user.click(
      screen.getByRole('radio', {
        name: 'knowledgeSpace.settings.retrievalMode.research',
      }),
    )
    const run = screen.getByRole('button', {
      name: 'knowledgeRetrieval.retrievalTest.run',
    })
    await user.click(run)
    await user.click(run)

    expect(apiMock.planResearch).toHaveBeenCalledOnce()
    resolvePlan?.({
      budget: { budget_usd: 1, exceeds_budget: false },
      estimates: {},
      knowledge_space_id: 'space-1',
      query: 'Compare the refund policies',
      retrieval_plan: { top_k: 8 },
      steps: [],
      strategy_version: 'research-dry-run-planner-v1',
    })
    await waitFor(() => expect(apiMock.createResearch).toHaveBeenCalledOnce())
  })

  // spec: knowledge-retrieval/run-is-triggered-twice
  it.each([
    {
      label: 'knowledgeSpace.settings.retrievalMode.fast',
      mode: 'fast',
    },
    {
      label: 'knowledgeSpace.settings.retrievalMode.deep',
      mode: 'deep',
    },
  ] as const)(
    'admits only one $mode query while the first Run request is pending',
    async ({ label, mode }) => {
      let resolveAdmission: ((value: Record<string, never>) => void) | undefined
      apiMock.queryAdmission.mockReturnValueOnce(
        new Promise<Record<string, never>>((resolve) => {
          resolveAdmission = resolve
        }),
      )
      const user = userEvent.setup({ delay: null })
      await renderPage()

      await user.type(
        screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
        `Run one ${mode} query`,
      )
      if (mode === 'deep') await user.click(screen.getByRole('radio', { name: label }))
      const run = screen.getByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.run',
      })
      act(() => {
        run.click()
        run.click()
      })

      await waitFor(() => expect(apiMock.queryAdmission).toHaveBeenCalledOnce())
      expect(apiMock.queryAdmission).toHaveBeenCalledWith({
        body: { mode, query: `Run one ${mode} query` },
        params: { control_space_id: 'space-1' },
      })
      expect(apiMock.streamQuery).not.toHaveBeenCalled()

      await act(async () => resolveAdmission?.({}))
      await waitFor(() => expect(apiMock.streamQuery).toHaveBeenCalledOnce())
    },
  )

  it('admits only one query when Retry is triggered twice while admission is pending', async () => {
    apiMock.traces = [
      {
        completed: false,
        created_at: '2026-07-29T00:00:00.000Z',
        duration_ms: 30_000,
        id: 'trace-failed',
        mode: 'fast',
        profile: {},
        query: 'Retry this query once',
        result_count: 0,
        scores: {},
        stages: [{ name: 'query.generate', status: 'error' }],
      },
    ]
    let resolveAdmission: ((value: Record<string, never>) => void) | undefined
    apiMock.queryAdmission.mockReturnValueOnce(
      new Promise<Record<string, never>>((resolve) => {
        resolveAdmission = resolve
      }),
    )
    await renderPage({ searchParams: '?trace=trace-failed' })

    const retry = await screen.findByRole('button', {
      name: 'knowledgeRetrieval.retrievalTest.retry',
    })
    act(() => {
      retry.click()
      retry.click()
    })

    await waitFor(() => expect(apiMock.queryAdmission).toHaveBeenCalledOnce())
    expect(apiMock.queryAdmission).toHaveBeenCalledWith({
      body: { mode: 'fast', query: 'Retry this query once' },
      params: { control_space_id: 'space-1' },
    })
    expect(apiMock.streamQuery).not.toHaveBeenCalled()

    await act(async () => resolveAdmission?.({}))
    await waitFor(() => expect(apiMock.streamQuery).toHaveBeenCalledOnce())
  })

  // spec: knowledge-retrieval/a-task-fails-after-finding-evidence
  // spec: knowledge-retrieval/retry-a-failed-research-task
  it('keeps retrieved evidence visible and retries a Research run that later fails', async () => {
    apiMock.createResearch.mockResolvedValueOnce({
      cost: {},
      created_at: 1_800_000_000,
      id: 'research-1',
      knowledge_space_id: 'space-1',
      metadata: {},
      query: 'Anything here?',
      stage: 'queued',
      updated_at: 1_800_000_000,
    })
    apiMock.partials = [
      {
        evidence_bundle: {
          items: [
            {
              citations: [
                {
                  documentAssetId: 'document-1',
                  documentVersion: 1,
                  sectionPath: ['Warranty'],
                  startOffset: 0,
                },
              ],
              metadata: {},
              nodeId: 'failed-research-evidence-1',
              score: 0.9,
              text: 'Evidence retrieved before generation failed',
            },
          ],
        },
        knowledge_space_id: 'space-1',
        research_task_job_id: 'research-1',
        sequence: 1,
      },
    ]
    apiMock.streamResearchEvents.mockImplementation(
      async ({ onEvent }: { onEvent: (event: Record<string, unknown>) => void }) => {
        onEvent({
          createdAt: '2027-01-15T08:00:01.000Z',
          id: 'research-failed-1',
          payload: { error: 'Published runtime snapshot unavailable' },
          researchTaskJobId: 'research-1',
          sequence: 1,
          stage: 'failed',
          type: 'research_task.failed',
        })
        return { cursor: '1', reconnect: false, terminal: true }
      },
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Anything here?',
    )
    await user.click(
      screen.getByRole('radio', {
        name: 'knowledgeSpace.settings.retrievalMode.research',
      }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    const record = await screen.findByRole('button', { name: /Anything here\?/ })
    expect(record).toHaveAttribute('aria-pressed', 'true')
    expect(record).toHaveTextContent('knowledgeRetrieval.retrievalTest.failedTitle')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('knowledgeErrors.taskFailure.research')
    expect(
      await screen.findByText('Evidence retrieved before generation failed'),
    ).toBeInTheDocument()
    expect(
      screen.queryByText('knowledgeRetrieval.retrievalTest.noChunksTitle'),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }))

    await waitFor(() => expect(apiMock.createResearch).toHaveBeenCalledTimes(2))
    expect(apiMock.createResearch).toHaveBeenLastCalledWith(
      {
        body: {
          budgetUsd: 1,
          mode: 'research',
          query: 'Anything here?',
          topK: 8,
        },
        params: { control_space_id: 'space-1' },
      },
      { context: expect.any(Object) },
    )
  })

  // spec: knowledge-retrieval/retry-a-failed-research-task
  it('retries a historical image-only Research task with its persisted image references', async () => {
    apiMock.researchTasks = [
      {
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-image-failed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: '',
        query_images: [{ upload_file_id: 'historical-image-1' }],
        stage: 'failed',
        updated_at: 1_800_000_005,
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?research=research-image-failed' })

    await user.click(
      await screen.findByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }),
    )

    await waitFor(() =>
      expect(apiMock.planResearch).toHaveBeenCalledWith({
        body: {
          mode: 'research',
          query: '',
          queryImages: [{ uploadFileId: 'historical-image-1' }],
        },
        params: { control_space_id: 'space-1' },
      }),
    )
    expect(apiMock.createResearch).toHaveBeenCalledWith(
      {
        body: {
          budgetUsd: 1,
          mode: 'research',
          query: '',
          queryImages: [{ uploadFileId: 'historical-image-1' }],
          topK: 8,
        },
        params: { control_space_id: 'space-1' },
      },
      { context: expect.any(Object) },
    )
  })

  // spec: knowledge-retrieval/retry-a-failed-research-task
  it('shows pending feedback while retrying a failed Research task', async () => {
    let rejectPlan: ((reason?: unknown) => void) | undefined
    apiMock.planResearch.mockReturnValueOnce(
      new Promise((_, reject) => {
        rejectPlan = reject
      }),
    )
    apiMock.researchTasks = [
      {
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-retry-pending',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Compare the sources',
        stage: 'failed',
        updated_at: 1_800_000_005,
      },
    ]
    await renderPage({ searchParams: '?research=research-retry-pending' })

    const retry = await screen.findByRole('button', {
      name: 'knowledgeRetrieval.retrievalTest.retry',
    })
    act(() => {
      retry.click()
      retry.click()
    })

    await waitFor(() => expect(retry).toHaveAttribute('aria-disabled', 'true'))
    expect(apiMock.planResearch).toHaveBeenCalledOnce()

    await act(async () => rejectPlan?.(new Error('Plan unavailable')))
    await waitFor(() => expect(retry).not.toHaveAttribute('aria-disabled'))
  })

  // spec: knowledge-retrieval/failure-needs-configuration
  it('routes a non-retryable Research failure to its required configuration', async () => {
    apiMock.researchTasks = [
      {
        cost: {},
        created_at: 1_800_000_000,
        failure: {
          action: 'configure_model',
          category: 'configuration',
          code: 'MODEL_PROFILE_ACTIVATION_INCOMPLETE',
          message: 'The selected model configuration is incomplete.',
          retryPolicy: 'after_configuration',
        },
        id: 'research-model-configuration-failed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Compare the sources',
        stage: 'failed',
        updated_at: 1_800_000_005,
      },
    ]

    await renderPage({ searchParams: '?research=research-model-configuration-failed' })

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('knowledgeErrors.taskFailure.modelConfiguration')
    expect(alert).toHaveTextContent('knowledgeRetrieval.retrievalTest.failedTitle')
    expect(
      screen.queryByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'common.datasetMenus.settings' })).toHaveAttribute(
      'href',
      '/datasets/new/space-1/settings',
    )
  })

  // spec: knowledge-retrieval/reopen-a-finished-task
  // spec: knowledge-retrieval/the-task-completes-while-it-is-watched
  it('collapses the research process when a running task completes', async () => {
    let emitResearchEvent:
      | ((event: {
          createdAt: string
          id: string
          payload: Record<string, unknown>
          researchTaskJobId: string
          sequence: number
          stage: string
          type: string
        }) => void)
      | undefined
    let resolveResearchStream:
      | ((value: { cursor: string; reconnect: boolean; terminal: boolean }) => void)
      | undefined
    apiMock.streamResearchEvents.mockImplementation(
      ({ onEvent }: { onEvent: typeof emitResearchEvent }) => {
        emitResearchEvent = onEvent
        return new Promise((resolve) => {
          resolveResearchStream = resolve
        })
      },
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Compare the refund policies',
    )
    await user.click(
      screen.getByRole('radio', {
        name: 'knowledgeSpace.settings.retrievalMode.research',
      }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    const processLog = await screen.findByRole('button', {
      name: 'knowledgeRetrieval.retrievalTest.processLog',
    })
    expect(processLog).toHaveAttribute('aria-pressed', 'true')
    const runningSummary = screen.getByRole('button', {
      name: /knowledgeRetrieval\.retrievalTest\.running/,
    })
    const cancelResearch = screen.getByRole('button', {
      name: 'knowledgeRetrieval.retrievalTest.cancel',
    })
    expect(runningSummary).toHaveAttribute('aria-expanded', 'true')
    expect(runningSummary).not.toContainElement(cancelResearch)

    act(() => {
      emitResearchEvent?.({
        createdAt: '2027-01-15T08:00:00.000Z',
        id: 'research-started',
        payload: {},
        researchTaskJobId: 'research-1',
        sequence: 1,
        stage: 'planning',
        type: 'research_task.started',
      })
      emitResearchEvent?.({
        createdAt: '2027-01-15T08:00:14.000Z',
        id: 'research-completed',
        payload: { details: { chunks: 3, documents: 1, sources: 1 } },
        researchTaskJobId: 'research-1',
        sequence: 2,
        stage: 'completed',
        type: 'research_task.stage_changed',
      })
    })

    const completedSummary = await screen.findByRole('button', {
      name: /knowledgeRetrieval\.retrievalTest\.completedIn.*14s/,
    })
    expect(processLog).toHaveAttribute('aria-pressed', 'false')
    expect(completedSummary).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('knowledgeRetrieval.retrievalTest.planning')).not.toBeInTheDocument()

    await user.click(processLog)

    expect(processLog).toHaveAttribute('aria-pressed', 'true')
    expect(completedSummary).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('knowledgeRetrieval.retrievalTest.planning')).toBeInTheDocument()

    await act(async () =>
      resolveResearchStream?.({ cursor: '2', reconnect: false, terminal: true }),
    )
  })

  // spec: knowledge-retrieval/watch-a-running-research-task
  it('replays research progress events and shows actual stage durations', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-completed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Compare the refund policies',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]
    apiMock.streamResearchEvents.mockImplementation(
      async ({
        onEvent,
      }: {
        onEvent: (event: {
          createdAt: string
          id: string
          payload: Record<string, unknown>
          researchTaskJobId: string
          sequence: number
          stage: string
          type: string
        }) => void
      }) => {
        const stages = [
          ['planning', 0],
          ['retrieving', 7],
          ['analyzing', 79_007],
          ['generating', 86_007],
          ['completed', 86_028],
        ] as const
        stages.forEach(([stage, milliseconds], index) =>
          onEvent({
            createdAt: new Date(1_800_000_000_000 + milliseconds).toISOString(),
            id: `event-${index + 1}`,
            payload: {
              ...(stage === 'retrieving'
                ? {
                    details: { questions: ['Compare the refund policies'], topK: 8 },
                    previousStage: 'planning',
                  }
                : {}),
              ...(stage === 'analyzing'
                ? {
                    details: {
                      results: [
                        {
                          chunkCount: 3,
                          createdAt: '2027-01-15T08:00:02.000Z',
                          question: 'Refund policy',
                          sourceId: 'internal-source-id',
                        },
                      ],
                      retrievalCount: 9,
                      sourceCount: 2,
                      unknownTotal: 9,
                    },
                    previousStage: 'retrieving',
                  }
                : {}),
              ...(stage === 'generating'
                ? {
                    details: { chunks: 3, retrievalCount: 9 },
                    previousStage: 'analyzing',
                  }
                : {}),
              ...(stage === 'completed'
                ? {
                    details: { chunks: 3, documents: 2, sources: 2 },
                    previousStage: 'generating',
                  }
                : {}),
            },
            researchTaskJobId: 'research-completed',
            sequence: index + 1,
            stage,
            type: index ? 'research_task.stage_changed' : 'research_task.started',
          }),
        )
        return { cursor: '5', reconnect: false, terminal: true }
      },
    )
    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?research=research-completed' })

    const processLog = screen.getByRole('button', {
      name: 'knowledgeRetrieval.retrievalTest.processLog',
    })
    expect(processLog).toHaveAttribute('aria-pressed', 'false')
    expect(
      screen.getByRole('link', { name: 'knowledgeRetrieval.retrievalTest.quality' }),
    ).toHaveAttribute('href', '/datasets/new/space-1/quality')
    await user.click(processLog)

    await waitFor(() =>
      expect(apiMock.streamCapability).toHaveBeenCalledWith({
        body: { control_space_id: 'space-1' },
        params: { task_id: 'research-completed' },
      }),
    )
    expect(apiMock.streamResearchEvents).toHaveBeenCalledWith(
      expect.objectContaining({
        capability: expect.objectContaining({ operation_id: 'streamResearchTask' }),
      }),
    )
    expect(await screen.findByText('7ms')).toBeInTheDocument()
    expect(screen.getByText('1m 19s')).toBeInTheDocument()
    expect(screen.getByText('7s')).toBeInTheDocument()
    expect(screen.getByText('21ms')).toBeInTheDocument()
    expect(screen.getAllByText('knowledgeSpace.sources: 2').length).toBeGreaterThan(0)
    expect(screen.getAllByText('knowledgeSpace.documents: 2').length).toBeGreaterThan(0)
    expect(screen.getAllByText('knowledgeSpace.chunkCount: 3').length).toBeGreaterThan(1)
    expect(screen.getAllByText('Compare the refund policies').length).toBeGreaterThan(0)
    expect(screen.getAllByText('knowledgeSpace.settings.topKLabel: 8').length).toBeGreaterThan(0)
    expect(screen.getAllByText('knowledgeSpace.retrievalCount: 9').length).toBeGreaterThan(1)
    expect(screen.getByText('Refund policy · 3 knowledgeSpace.chunkCount')).toBeInTheDocument()
    expect(screen.queryByText('internal-source-id')).not.toBeInTheDocument()
    expect(screen.queryByText('2027-01-15T08:00:02.000Z')).not.toBeInTheDocument()
    expect(screen.queryByText(/unknown.*9/i)).not.toBeInTheDocument()
    expect(apiMock.refetchTasks).not.toHaveBeenCalled()
  })

  it('does not mix persisted stage details with fallback zero counts', async () => {
    apiMock.researchTasks = [
      {
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-analyzing',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'What are the data classification rules?',
        stage: 'analyzing',
        top_k: 10,
        updated_at: 1_800_000_010,
      },
    ]
    apiMock.streamResearchEvents.mockImplementation(
      async ({ onEvent }: { onEvent: (event: Record<string, unknown>) => void }) => {
        const stages = ['queued', 'planning', 'retrieving', 'analyzing'] as const
        stages.forEach((stage, index) =>
          onEvent({
            createdAt: new Date(1_800_000_000_000 + index * 1000).toISOString(),
            id: `active-event-${index + 1}`,
            payload: {
              ...(stage === 'retrieving'
                ? {
                    details: {
                      topK: 10,
                      questions: ['What are the data classification rules?'],
                    },
                    previousStage: 'planning',
                  }
                : {}),
              ...(stage === 'analyzing'
                ? {
                    details: {
                      results: [
                        {
                          chunkCount: 10,
                          question: 'What are the data classification rules?',
                        },
                      ],
                      retrievalCount: 50,
                    },
                    previousStage: 'retrieving',
                  }
                : {}),
            },
            researchTaskJobId: 'research-analyzing',
            sequence: index + 1,
            stage,
            type: index ? 'research_task.stage_changed' : 'research_task.started',
          }),
        )
        return { cursor: '4', reconnect: false, terminal: false }
      },
    )

    await renderPage({ searchParams: '?research=research-analyzing' })

    const plannedTopK = await screen.findByText('knowledgeSpace.settings.topKLabel: 10')
    const plannedDetails = plannedTopK.parentElement
    expect(plannedDetails).not.toBeNull()
    const plannedQuestion = within(plannedDetails!).getByText(
      'What are the data classification rules?',
    )
    expect(plannedQuestion.compareDocumentPosition(plannedTopK)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    )
    expect(
      await screen.findByText(
        'What are the data classification rules? · 10 knowledgeSpace.chunkCount',
      ),
    ).toBeInTheDocument()
    expect(
      screen.queryByText('What are the data classification rules? · 0 knowledgeSpace.chunkCount'),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('knowledgeSpace.chunkCount: 0')).not.toBeInTheDocument()
    expect(screen.queryByText('knowledgeSpace.documents: 0')).not.toBeInTheDocument()
  })

  it('fills historical research stages from persisted task and evidence data', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-legacy',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Where is the warranty policy?',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]
    apiMock.streamResearchEvents.mockImplementation(
      async ({ onEvent }: { onEvent: (event: Record<string, unknown>) => void }) => {
        const stages = ['planning', 'retrieving', 'analyzing', 'generating', 'completed']
        stages.forEach((stage, index) =>
          onEvent({
            createdAt: new Date(1_800_000_000_000 + index * 1000).toISOString(),
            id: `legacy-event-${index + 1}`,
            payload: {},
            researchTaskJobId: 'research-legacy',
            sequence: index + 1,
            stage,
            type: index ? 'research_task.stage_changed' : 'research_task.started',
          }),
        )
        return { cursor: '5', reconnect: false, terminal: true }
      },
    )
    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?research=research-legacy' })

    await user.click(
      screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.processLog' }),
    )

    expect(
      await screen.findByText('Where is the warranty policy? · 0 knowledgeSpace.chunkCount'),
    ).toBeInTheDocument()
    expect(screen.getAllByText('knowledgeSpace.chunkCount: 0').length).toBeGreaterThan(0)
    expect(screen.getAllByText('knowledgeSpace.documents: 0').length).toBeGreaterThan(0)
    expect(screen.getAllByText('knowledgeSpace.sources: 0').length).toBeGreaterThan(0)
  })

  // spec: knowledge-retrieval/read-a-workflow-record-without-timing-data
  it('keeps counts visible for workflow records without a measured duration', async () => {
    apiMock.traces = [0, 2].map((count) => ({
      completed: true,
      created_at: '2026-07-29T00:00:00.000Z',
      id: `workflow-${count}`,
      mode: 'deep',
      profile: {},
      query: `Workflow query ${count}`,
      result_count: count,
      scores: {},
      source: 'workflow',
      stages: [],
    }))

    await renderPage()
    for (const count of [0, 2]) {
      const record = screen.getByRole('button', { name: new RegExp(`Workflow query ${count}`) })
      expect(record).toHaveTextContent(
        `knowledgeRetrieval.retrievalTest.recordCount:{"count":${count}}`,
      )
      expect(record).not.toHaveTextContent('0ms')
    }
  })

  it('replaces the just-now label after the first minute', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, advanceTimeDelta: 1 })
    try {
      const now = Date.parse('2026-07-29T09:04:30Z')
      vi.setSystemTime(now)
      apiMock.traces = [
        {
          completed: true,
          created_at: new Date(now - 30_000).toISOString(),
          id: 'trace-recent',
          mode: 'fast',
          profile: {},
          query: 'A recent retrieval run',
          scores: {},
          stages: [],
        },
      ]

      await renderPage()

      expect(screen.getAllByText('knowledgeSpace.retrievalTest.justNow')).not.toHaveLength(0)
      act(() => vi.advanceTimersByTime(30_001))
      expect(screen.queryAllByText('knowledgeSpace.retrievalTest.justNow')).toHaveLength(0)
      expect(screen.getByRole('button', { name: /A recent retrieval run/ })).toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  // spec: knowledge-retrieval/first-visit-to-a-new-knowledge-base
  // spec: knowledge-retrieval/open-the-page-with-existing-records
  it('selects the newest persisted record instead of showing the no-runs empty state', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-newest',
        mode: 'fast',
        profile: {},
        query: 'Newest persisted query',
        result_count: 0,
        scores: {},
        stages: [],
      },
      {
        completed: true,
        created_at: '2026-07-28T00:00:00.000Z',
        id: 'trace-older',
        mode: 'fast',
        profile: {},
        query: 'Older persisted query',
        result_count: 0,
        scores: {},
        stages: [],
      },
    ]

    await renderPage()

    expect(screen.getByRole('button', { name: /Newest persisted query/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(
      screen.queryByText('knowledgeRetrieval.retrievalTest.emptyTitle'),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-retrieval/history-arrives-after-the-user-started-typing
  it('keeps an unsent draft when history resolves after the user started typing', async () => {
    apiMock.traces = []
    const user = userEvent.setup({ delay: null })
    await renderPage()

    const composer = screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder')
    await user.type(composer, 'My unsent draft')
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-newest',
        mode: 'fast',
        profile: {},
        query: 'Newest persisted query',
        result_count: 0,
        scores: {},
        stages: [],
      },
    ]
    await refetchQueries()

    const record = await screen.findByRole('button', { name: /Newest persisted query/ })
    expect(composer).toHaveValue('My unsent draft')
    expect(record).toHaveAttribute('aria-pressed', 'false')

    // Explicitly switching to a history record still restores that record's query.
    await user.click(record)
    expect(composer).toHaveValue('Newest persisted query')
  })

  // spec: knowledge-retrieval/watch-the-answer-being-written
  it('renders generated Research answer deltas while the task is still active', async () => {
    apiMock.researchTasks = [
      {
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-active',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'What is the warranty?',
        stage: 'generating',
        updated_at: 1_800_000_005,
      },
    ]
    apiMock.streamResearchEvents.mockImplementation(
      async ({ onEvent }: { onEvent: (event: Record<string, unknown>) => void }) => {
        onEvent({
          createdAt: '2027-01-15T08:00:10.000Z',
          id: 'answer-1',
          payload: { delta: 'The warranty ', executionAttempt: 1, offset: 0 },
          researchTaskJobId: 'research-active',
          sequence: 1,
          stage: 'generating',
          type: 'research_task.answer_delta',
        })
        onEvent({
          createdAt: '2027-01-15T08:00:11.000Z',
          id: 'answer-2',
          payload: { delta: 'is two years.', executionAttempt: 1, offset: 13 },
          researchTaskJobId: 'research-active',
          sequence: 2,
          stage: 'generating',
          type: 'research_task.answer_delta',
        })
        return { cursor: '2', reconnect: false, terminal: false }
      },
    )
    await renderPage({ searchParams: '?research=research-active' })

    const answer = await screen.findByText('The warranty is two years.')
    expect(answer.closest('[aria-live="polite"]')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', {
        name: 'knowledgeRetrieval.retrievalTest.generatingActive',
      }),
    ).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/reopen-a-finished-task
  // spec: knowledge-retrieval/research-returns-an-answer-with-evidence
  it('shows the persisted final answer when reopening completed Research history', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-completed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'What is the warranty?',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]
    apiMock.partials = [
      {
        answer: 'The persisted warranty answer.',
        evidence_bundle: {},
        knowledge_space_id: 'space-1',
        research_task_job_id: 'research-completed',
        sequence: 1,
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.click(screen.getByRole('button', { name: /What is the warranty\?/ }))

    expect(await screen.findByText('The persisted warranty answer.')).toBeInTheDocument()
    expect(
      screen.queryByText('knowledgeRetrieval.retrievalTest.noChunksTitle'),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'knowledgeRetrieval.retrievalTest.generating' }),
    ).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/jump-from-a-citation-to-its-chunk
  // spec: knowledge-retrieval/see-the-first-chunks-of-a-result
  it('expands hidden evidence and jumps to a generated answer citation', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-completed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'What is the warranty?',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]
    apiMock.partials = [
      {
        answer: 'The seventh source contains the relevant detail. [7]',
        evidence_bundle: {
          items: Array.from({ length: 10 }, (_, index) => ({
            id: `chunk-${index + 1}`,
            score: 1,
            text: `Evidence ${index + 1}`,
            title: `Chunk ${index + 1}`,
          })),
        },
        knowledge_space_id: 'space-1',
        research_task_job_id: 'research-completed',
        sequence: 1,
      },
    ]
    const scrollIntoView = vi
      .spyOn(HTMLElement.prototype, 'scrollIntoView')
      .mockImplementation(() => undefined)
    const user = userEvent.setup({ delay: null })

    await renderPage({ searchParams: '?research=research-completed' })

    expect(screen.queryByRole('heading', { name: 'Chunk 7' })).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: '[7]' }))

    const citedEvidence = screen.getByRole('heading', { name: 'Chunk 7' }).closest('article')
    expect(citedEvidence).toHaveFocus()
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'center' })
  })

  // spec: knowledge-retrieval/start-a-research-task
  it('keeps the selected research record in the URL', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-completed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'What is the warranty?',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]
    const user = userEvent.setup({ delay: null })
    const { onUrlUpdate } = await renderPage()

    await user.click(screen.getByRole('button', { name: /What is the warranty\?/ }))

    await waitFor(() => {
      const urlUpdate = onUrlUpdate.mock.calls.at(-1)?.[0]
      expect(urlUpdate?.searchParams.get('research')).toBe('research-completed')
      expect(urlUpdate?.searchParams.get('trace')).toBeNull()
      expect(urlUpdate?.options.history).toBe('push')
      expect(urlUpdate?.options.shallow).toBe(false)
    })
  })

  // spec: knowledge-retrieval/leave-the-page-during-research
  it('restores a selected research record from the URL', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-completed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'What is the warranty?',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]

    await renderPage({ searchParams: '?research=research-completed' })

    expect(screen.getByRole('button', { name: /What is the warranty\?/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(
      screen.getByRole('heading', { name: 'knowledgeRetrieval.retrievalTest.researchResult' }),
    ).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/open-a-link-to-an-old-research-task
  it('loads a research deep link even when the task is not in the first history page', async () => {
    apiMock.researchDetail = {
      completed_at: 1_800_000_025,
      cost: {},
      created_at: 1_800_000_000,
      id: 'research-older',
      knowledge_space_id: 'space-1',
      metadata: {},
      mode: 'research',
      query: 'An older research question',
      stage: 'completed',
      updated_at: 1_800_000_025,
    }

    await renderPage({ searchParams: '?research=research-older' })

    expect(
      screen.getByRole('heading', { name: 'knowledgeRetrieval.retrievalTest.researchResult' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder')).toHaveValue(
      'An older research question',
    )
  })

  // spec: knowledge-retrieval/open-a-link-to-an-old-research-task
  it('keeps an older research deep link in a loading state until its detail arrives', async () => {
    apiMock.researchDetailPending = true

    await renderPage({ searchParams: '?research=research-older' })

    expect(screen.getByRole('status')).toBeInTheDocument()
    expect(
      screen.queryByText('knowledgeRetrieval.retrievalTest.noChunksTitle'),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.keepGoldenQuestion',
      }),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-retrieval/a-saved-record-cannot-be-loaded
  // spec: knowledge-retrieval/the-linked-record-fails-to-load
  it('shows and retries an older research deep-link detail failure', async () => {
    apiMock.researchDetailError = true
    const user = userEvent.setup({ delay: null })

    await renderPage({ searchParams: '?research=research-older' })

    expect(screen.getByRole('alert')).toHaveTextContent(
      'knowledgeRetrieval.retrievalTest.failedDescription',
    )
    expect(
      screen.queryByText('knowledgeRetrieval.retrievalTest.noChunksTitle'),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }))
    expect(apiMock.refetchResearchDetail).toHaveBeenCalledOnce()
  })

  // spec: knowledge-retrieval/load-older-records
  it('loads older trace and research history pages', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'First page query',
        scores: {},
        stages: [],
      },
    ]
    apiMock.tracesHasNextPage = true
    apiMock.researchHasNextPage = true
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))

    expect(apiMock.fetchNextTraces).toHaveBeenCalledOnce()
    expect(apiMock.fetchNextTasks).toHaveBeenCalledOnce()
  })

  // spec: knowledge-retrieval/expand-the-chunk-list
  // spec: knowledge-retrieval/load-further-pages-of-evidence
  it('continues loading paginated trace evidence', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'Paginated evidence',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidenceHasNextPage = true

    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?trace=trace-1' })

    expect(apiMock.fetchNextEvidence).not.toHaveBeenCalled()
    await user.click(
      screen.getByRole('button', {
        name: /knowledgeRetrieval\.retrievalTest\.showAllChunks/,
      }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))
    expect(apiMock.fetchNextEvidence).toHaveBeenCalledOnce()
  })

  // spec: knowledge-retrieval/see-the-first-chunks-of-a-result
  it('does not carry the expanded evidence state to a URL-selected result', async () => {
    apiMock.traces = ['trace-1', 'trace-2'].map((id) => ({
      completed: true,
      created_at: '2026-07-29T00:00:00.000Z',
      id,
      mode: 'fast',
      profile: {},
      query: `${id} query`,
      scores: {},
      stages: [],
    }))
    apiMock.evidence = {
      data: Array.from({ length: 4 }, (_, index) => ({
        kind: 'resource',
        metadata: { text: `Evidence ${index + 1}` },
        name: `chunk-${index + 1}`,
        path: `/queries/evidence/chunk-${index + 1}`,
        resourceType: 'node',
        targetId: `chunk-${index + 1}`,
      })),
      next_cursor: null,
      truncated: false,
    }
    const user = userEvent.setup({ delay: null })

    function NavigationHarness() {
      const [searchParams, setSearchParams] = useState('?trace=trace-1')
      return (
        <QueryTestingAdapter searchParams={searchParams}>
          <button type="button" onClick={() => setSearchParams('?trace=trace-2')}>
            Navigate to trace 2
          </button>
          <RetrievalTestPage knowledgeSpaceId="space-1" />
        </QueryTestingAdapter>
      )
    }

    renderWithConsoleQuery(
      <KnowledgeSpaceTestProvider>
        <NavigationHarness />
      </KnowledgeSpaceTestProvider>,
    )
    await settle()

    const showAllName = /knowledgeRetrieval\.retrievalTest\.showAllChunks/
    await user.click(screen.getByRole('button', { name: showAllName }))
    expect(screen.queryByRole('button', { name: showAllName })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Navigate to trace 2' }))

    expect(await screen.findByRole('button', { name: showAllName })).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/a-later-page-of-evidence-fails-to-load
  it('keeps partial trace evidence visible and retries a failed next page', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'Paginated evidence',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: { text: 'Evidence from the first page.' },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
      next_cursor: 'page-2',
      truncated: true,
    }
    apiMock.evidenceHasNextPage = true
    apiMock.evidenceFetchNextPageError = true
    const user = userEvent.setup({ delay: null })

    await renderPage({ searchParams: '?trace=trace-1' })

    expect(screen.getByText('Evidence from the first page.')).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: /knowledgeRetrieval\.retrievalTest\.showAllChunks/ }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(apiMock.fetchNextEvidence).toHaveBeenCalledOnce()
    expect(
      screen.queryByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.keepGoldenQuestion',
      }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }))
    await waitFor(() => expect(apiMock.fetchNextEvidence).toHaveBeenCalledTimes(2))
  })

  // spec: knowledge-retrieval/load-further-pages-of-evidence
  it('continues loading paginated research partials', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-completed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Paginated research evidence',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]
    apiMock.partialsHasNextPage = true

    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?research=research-completed' })

    expect(apiMock.fetchNextPartials).not.toHaveBeenCalled()
    await user.click(
      screen.getByRole('button', {
        name: /knowledgeRetrieval\.retrievalTest\.showAllChunks/,
      }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))
    expect(apiMock.fetchNextPartials).toHaveBeenCalledOnce()
  })

  it('keeps a partial research answer visible and retries a failed next page', async () => {
    apiMock.researchTasks = [
      {
        completed_at: 1_800_000_025,
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-completed',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Paginated research evidence',
        stage: 'completed',
        updated_at: 1_800_000_025,
      },
    ]
    apiMock.partials = [
      {
        answer: 'The first page of the research answer.',
        evidence_bundle: {},
        knowledge_space_id: 'space-1',
        research_task_job_id: 'research-completed',
        sequence: 1,
      },
    ]
    apiMock.partialsHasNextPage = true
    apiMock.partialsFetchNextPageError = true
    const user = userEvent.setup({ delay: null })

    await renderPage({ searchParams: '?research=research-completed' })

    expect(await screen.findByText('The first page of the research answer.')).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: /knowledgeRetrieval\.retrievalTest\.showAllChunks/ }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeSpace.loadMore' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(apiMock.fetchNextPartials).toHaveBeenCalledOnce()
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }))
    await waitFor(() => expect(apiMock.fetchNextPartials).toHaveBeenCalledTimes(2))
  })

  // spec: knowledge-retrieval/the-live-connection-drops
  it('reconnects an active research event stream from its latest cursor', async () => {
    apiMock.researchTasks = [
      {
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-active',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Compare the refund policies',
        stage: 'retrieving',
        updated_at: 1_800_000_005,
      },
    ]
    apiMock.streamResearchEvents
      .mockResolvedValueOnce({ cursor: '3', reconnect: true, terminal: false })
      .mockResolvedValueOnce({ cursor: '4', reconnect: false, terminal: true })
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.click(screen.getByRole('button', { name: /Compare the refund policies/ }))

    await waitFor(() => expect(apiMock.streamCapability).toHaveBeenCalledTimes(2))
    expect(apiMock.streamResearchEvents).toHaveBeenNthCalledWith(
      2,
      expect.objectContaining({ cursor: '3' }),
    )
  })

  // spec: knowledge-retrieval/the-task-completes-while-it-is-watched
  it('refreshes final partials once when a streamed task completes', async () => {
    const activeTask = {
      cost: {},
      created_at: 1_800_000_000,
      id: 'research-active',
      knowledge_space_id: 'space-1',
      metadata: {},
      mode: 'research',
      query: 'Compare the refund policies',
      stage: 'retrieving',
      updated_at: 1_800_000_005,
    }
    apiMock.researchTasks = [activeTask]
    apiMock.refetchTasks.mockImplementation(async () => {
      apiMock.researchTasks = [
        {
          ...activeTask,
          completed_at: 1_800_000_025,
          stage: 'completed',
          updated_at: 1_800_000_025,
        },
      ]
      apiMock.partials = [
        {
          answer: 'The final research answer.',
          evidence_bundle: {},
          knowledge_space_id: 'space-1',
          research_task_job_id: 'research-active',
          sequence: 9,
        },
      ]
    })
    apiMock.streamResearchEvents.mockImplementation(
      async ({
        onEvent,
      }: {
        onEvent: (event: {
          createdAt: string
          id: string
          payload: Record<string, unknown>
          researchTaskJobId: string
          sequence: number
          stage: string
          type: string
        }) => void
      }) => {
        onEvent({
          createdAt: '2027-01-15T08:00:25.000Z',
          id: 'event-completed',
          payload: {},
          researchTaskJobId: 'research-active',
          sequence: 5,
          stage: 'completed',
          type: 'research_task.stage_changed',
        })
        return { cursor: '5', reconnect: false, terminal: true }
      },
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.click(screen.getByRole('button', { name: /Compare the refund policies/ }))

    await waitFor(() => expect(apiMock.refetchTasks).toHaveBeenCalledOnce())
    expect(await screen.findByText('The final research answer.')).toBeInTheDocument()
    expect(server.reads.get('partials')).toBe(2)
  })

  it('refreshes a deep-linked research detail when its stream reaches a terminal stage', async () => {
    apiMock.researchDetail = {
      cost: {},
      created_at: 1_800_000_000,
      id: 'research-older',
      knowledge_space_id: 'space-1',
      metadata: {},
      mode: 'research',
      query: 'An older research question',
      stage: 'generating',
      updated_at: 1_800_000_005,
    }
    apiMock.streamResearchEvents.mockImplementation(
      async ({ onEvent }: { onEvent: (event: Record<string, unknown>) => void }) => {
        onEvent({
          createdAt: '2027-01-15T08:00:25.000Z',
          id: 'event-completed',
          payload: {},
          researchTaskJobId: 'research-older',
          sequence: 5,
          stage: 'completed',
          type: 'research_task.stage_changed',
        })
        return { cursor: '5', reconnect: false, terminal: true }
      },
    )

    await renderPage({ searchParams: '?research=research-older' })

    await waitFor(() => expect(apiMock.refetchResearchDetail).toHaveBeenCalledOnce())
  })

  // spec: knowledge-retrieval/watch-a-running-research-task
  // spec: knowledge-retrieval/watch-the-answer-being-written
  it('shows retrieved Research chunks during generation without reloading the page', async () => {
    apiMock.partials = [
      {
        evidence_bundle: {
          items: [
            {
              citations: [
                {
                  documentAssetId: 'document-1',
                  documentVersion: 1,
                  sectionPath: ['Warranty'],
                  startOffset: 0,
                },
              ],
              metadata: {},
              nodeId: 'chunk-live-1',
              score: 0.9,
              text: 'Retrieved warranty evidence',
            },
          ],
        },
        knowledge_space_id: 'space-1',
        research_task_job_id: 'research-1',
        sequence: 1,
      },
    ]
    apiMock.streamResearchEvents.mockImplementation(
      async ({
        onEvent,
      }: {
        onEvent: (event: {
          createdAt: string
          id: string
          payload: Record<string, unknown>
          researchTaskJobId: string
          sequence: number
          stage: string
          type: string
        }) => void
      }) => {
        onEvent({
          createdAt: '2027-01-15T08:00:20.000Z',
          id: 'event-generating',
          payload: {
            details: { chunks: 1, retrievalCount: 1 },
            previousStage: 'analyzing',
          },
          researchTaskJobId: 'research-1',
          sequence: 6,
          stage: 'generating',
          type: 'research_task.stage_changed',
        })
        return { cursor: '6', reconnect: false, terminal: false }
      },
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Compare the refund policies',
    )
    await user.click(
      screen.getByRole('radio', {
        name: 'knowledgeSpace.settings.retrievalMode.research',
      }),
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    expect(await screen.findByText('Retrieved warranty evidence')).toBeInTheDocument()
    expect(
      screen.queryByText('knowledgeRetrieval.retrievalTest.noChunksTitle'),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-retrieval/try-to-run-another-query-during-research
  it('does not let the composer shortcut bypass an active research task', async () => {
    apiMock.researchTasks = [
      {
        cost: {},
        created_at: 1_800_000_000,
        id: 'research-active',
        knowledge_space_id: 'space-1',
        metadata: {},
        mode: 'research',
        query: 'Compare the refund policies',
        stage: 'retrieving',
        updated_at: 1_800_000_005,
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage()

    expect(
      screen.getByText('knowledgeRetrieval.retrievalTest.retrievingActive · 2/4'),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Compare the refund policies/ }))
    const queryInput = screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder')
    expect(
      screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }),
    ).toBeDisabled()

    await user.click(queryInput)
    await user.keyboard('{Control>}{Enter}{/Control}')

    expect(apiMock.planResearch).not.toHaveBeenCalled()
    expect(apiMock.queryAdmission).not.toHaveBeenCalled()
  })

  // spec: knowledge-retrieval/choose-a-bad-case-reason
  // spec: knowledge-retrieval/flag-a-poor-result
  it('persists a selected trace as a production bad case', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'Why did retrieval miss the refund exception?',
        scores: {},
        stages: [],
      },
    ]
    const user = userEvent.setup({ delay: null })
    const { queryClient } = await renderPage({ searchParams: '?trace=trace-1' })
    const listKey = seedInfiniteList(
      queryClient,
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.quality.badCases.get,
    )

    expect(
      screen.queryByRole('link', { name: 'knowledgeRetrieval.retrievalTest.quality' }),
    ).not.toBeInTheDocument()
    const makeBadCaseButton = screen.getByRole('button', {
      name: 'knowledgeRetrieval.retrievalTest.makeBadCase',
    })
    await user.click(makeBadCaseButton)
    expect(apiMock.createBadCase).not.toHaveBeenCalled()
    await user.click(
      await screen.findByRole('menuitem', {
        name: 'knowledgeSpace.qualityPage.reasonValues.lowScore',
      }),
    )

    await waitFor(() =>
      expect(apiMock.createBadCase).toHaveBeenCalledWith(
        {
          body: {
            reason: 'low-score',
            tags: ['retrieval-test'],
            trace_id: 'trace-1',
          },
          params: { control_space_id: 'space-1' },
        },
        { context: expect.any(Object) },
      ),
    )
    await waitFor(() => expect(queryClient.getQueryState(listKey)?.isInvalidated).toBe(true))
    expect(screen.getByText('knowledgeRetrieval.retrievalTest.savedBadCase')).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'knowledgeRetrieval.retrievalTest.viewInQuality' }),
    ).toHaveAttribute('href', '/datasets/new/space-1/quality?tab=bad-cases')
  })

  // spec: knowledge-retrieval/viewer-inspects-a-result
  it('hides quality mutations from viewers of retrieval traces', async () => {
    knowledgeSpacePermissionState.keys = []
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-viewer',
        mode: 'fast',
        profile: {},
        query: 'View this result without changing quality data',
        scores: {},
        stages: [],
      },
    ]

    await renderPage({ searchParams: '?trace=trace-viewer' })

    expect(
      await screen.findAllByText('View this result without changing quality data'),
    ).not.toHaveLength(0)
    expect(
      screen.queryByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.makeBadCase',
      }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.keepGoldenQuestion',
      }),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-retrieval/keep-a-result-as-a-golden-question
  it('lets the user select retrieved evidence before keeping a golden question', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'What is useEffect?',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: {
            score: 0.9,
            text: 'useEffect synchronizes a component with an external system.',
          },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })
    const { queryClient } = await renderPage({ searchParams: '?trace=trace-1' })
    const listKey = seedInfiniteList(
      queryClient,
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.get,
    )
    // The Quality evaluation dialog counts active questions from plain page queries.
    const activeCountKey =
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.goldenQuestions.get.queryKey({
        input: { params: { control_space_id: 'space-1' }, query: { limit: 100 } },
      })
    queryClient.setQueryData(activeCountKey, { data: [], next_cursor: null })

    await user.click(
      screen.getByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.keepGoldenQuestion',
      }),
    )

    const dialog = await screen.findByRole('dialog', {
      name: 'knowledgeQuality.qualityPage.promoteTitle',
    })
    expect(apiMock.createGolden).not.toHaveBeenCalled()
    expect(
      within(dialog).getByPlaceholderText('knowledgeQuality.qualityPage.questionPlaceholder'),
    ).toHaveValue('What is useEffect?')
    await user.click(
      within(dialog).getByText('useEffect synchronizes a component with an external system.'),
    )
    await user.type(
      within(dialog).getByPlaceholderText('knowledgeQuality.qualityPage.annotationPlaceholder'),
      'The answer must cite the retrieved useEffect evidence.',
    )
    await user.click(
      within(dialog).getByRole('button', {
        name: 'knowledgeQuality.qualityPage.promote',
      }),
    )

    await waitFor(() =>
      expect(apiMock.createGolden).toHaveBeenCalledWith({
        body: {
          annotation: 'The answer must cite the retrieved useEffect evidence.',
          expected_evidence_ids: ['chunk-1'],
          match_policy: 'all',
          question: 'What is useEffect?',
          tags: ['retrieval-test'],
        },
        params: { control_space_id: 'space-1' },
      }),
    )
    await waitFor(() => expect(queryClient.getQueryState(listKey)?.isInvalidated).toBe(true))
    expect(queryClient.getQueryState(activeCountKey)?.isInvalidated).toBe(true)
    expect(
      screen.getByText('knowledgeRetrieval.retrievalTest.savedGoldenQuestion'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'knowledgeRetrieval.retrievalTest.viewInQuality' }),
    ).toHaveAttribute('href', '/datasets/new/space-1/quality')
  })

  // spec: knowledge-retrieval/saving-the-golden-question-fails
  it('shows a failed golden promotion once, with the translated reason in the dialog', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    const message = 'This workspace cannot save more golden questions'
    apiMock.createGolden.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 403 }), { code: 'limit_exceeded', message }),
    )
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'What is useEffect?',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: { score: 0.9, text: 'useEffect synchronizes a component.' },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })
    await renderPage({ errorToasts: true, searchParams: '?trace=trace-1' })

    await user.click(
      await screen.findByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.keepGoldenQuestion',
      }),
    )
    const dialog = await screen.findByRole('dialog', {
      name: 'knowledgeQuality.qualityPage.promoteTitle',
    })
    await user.click(
      within(dialog).getByRole('button', { name: 'knowledgeQuality.qualityPage.promote' }),
    )

    expect(await within(dialog).findByText('requestErrors.code.limit_exceeded')).toBeVisible()
    expect(errorToast).not.toHaveBeenCalled()
  })

  // spec: knowledge-retrieval/saving-the-golden-question-fails
  it('keeps the promotion dialog open while its save is pending, so its failure is still shown', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    const message = 'This workspace cannot save more golden questions'
    let rejectCreate!: (reason: unknown) => void
    apiMock.createGolden.mockReturnValueOnce(
      new Promise((_resolve, reject) => {
        rejectCreate = reject
      }),
    )
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'What is useEffect?',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: { score: 0.9, text: 'useEffect synchronizes a component.' },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })
    await renderPage({ errorToasts: true, searchParams: '?trace=trace-1' })

    await user.click(
      await screen.findByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.keepGoldenQuestion',
      }),
    )
    const dialog = await screen.findByRole('dialog', {
      name: 'knowledgeQuality.qualityPage.promoteTitle',
    })
    await user.click(
      within(dialog).getByRole('button', { name: 'knowledgeQuality.qualityPage.promote' }),
    )
    await waitFor(() => expect(apiMock.createGolden).toHaveBeenCalledOnce())
    await user.click(
      within(dialog).getByRole('button', { name: 'knowledgeQuality.qualityPage.closeDialog' }),
    )
    await user.keyboard('{Escape}')
    expect(dialog).toBeInTheDocument()

    await act(async () =>
      rejectCreate(
        createHttpError(new Response(null, { status: 403 }), { code: 'limit_exceeded', message }),
      ),
    )
    expect(await within(dialog).findByText('requestErrors.code.limit_exceeded')).toBeVisible()
    expect(errorToast).not.toHaveBeenCalled()
  })

  it('loads a deep-linked trace detail when it is not present in the first list page', async () => {
    apiMock.traceDetail = {
      completed: true,
      created_at: '2026-07-01T00:00:00.000Z',
      id: 'trace-old',
      mode: 'deep',
      profile: {},
      query: 'An older production question',
      scores: {},
      stages: [],
    }
    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?trace=trace-old' })

    expect(
      screen.getByRole('heading', {
        name: 'knowledgeRetrieval.retrievalTest.result',
      }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.makeBadCase',
      }),
    )
    await user.click(
      await screen.findByRole('menuitem', {
        name: 'knowledgeSpace.qualityPage.reasonValues.retrievalMiss',
      }),
    )

    await waitFor(() =>
      expect(apiMock.createBadCase).toHaveBeenCalledWith(
        {
          body: {
            reason: 'retrieval-miss',
            tags: ['retrieval-test'],
            trace_id: 'trace-old',
          },
          params: { control_space_id: 'space-1' },
        },
        { context: expect.any(Object) },
      ),
    )
  })

  // spec: knowledge-quality/replay-a-bad-case
  // spec: knowledge-retrieval/open-a-re-test-link
  it('runs a one-shot retest from a linked production trace', async () => {
    apiMock.traceDetail = {
      completed: true,
      created_at: '2026-07-01T00:00:00.000Z',
      id: 'trace-old',
      mode: 'deep',
      profile: {},
      query: 'Retest the refund exception',
      scores: {},
      stages: [],
    }
    const { onUrlUpdate } = await renderPage({
      searchParams: '?trace=trace-old&retest=trace-old',
    })

    await waitFor(() =>
      expect(apiMock.queryAdmission).toHaveBeenCalledWith({
        body: { mode: 'deep', query: 'Retest the refund exception' },
        params: { control_space_id: 'space-1' },
      }),
    )
    expect(apiMock.queryAdmission).toHaveBeenCalledTimes(1)
    expect(onUrlUpdate).toHaveBeenCalled()
  })

  // spec: knowledge-retrieval/open-a-re-test-link
  it('runs a one-shot retest from a linked image-only trace', async () => {
    apiMock.traceDetail = {
      completed: true,
      created_at: '2026-07-01T00:00:00.000Z',
      id: 'trace-image',
      mode: 'fast',
      profile: {},
      query: '',
      query_images: [{ upload_file_id: 'trace-image-1' }],
      scores: {},
      stages: [],
    }
    await renderPage({ searchParams: '?trace=trace-image&retest=trace-image' })

    await waitFor(() =>
      expect(apiMock.queryAdmission).toHaveBeenCalledWith({
        body: { mode: 'fast', query: '', queryImages: [{ uploadFileId: 'trace-image-1' }] },
        params: { control_space_id: 'space-1' },
      }),
    )
    expect(apiMock.queryAdmission).toHaveBeenCalledTimes(1)
  })

  it('persists an image-only trace as a bad case', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-image',
        mode: 'fast',
        profile: {},
        query: '',
        query_images: [{ upload_file_id: 'trace-image-1' }],
        scores: {},
        stages: [],
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?trace=trace-image' })

    await user.click(
      screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.makeBadCase' }),
    )
    await user.click(
      await screen.findByRole('menuitem', {
        name: 'knowledgeSpace.qualityPage.reasonValues.lowScore',
      }),
    )

    await waitFor(() =>
      expect(apiMock.createBadCase).toHaveBeenCalledWith(
        {
          body: { reason: 'low-score', tags: ['retrieval-test'], trace_id: 'trace-image' },
          params: { control_space_id: 'space-1' },
        },
        { context: expect.any(Object) },
      ),
    )
  })

  // spec: knowledge-retrieval/open-a-chunk
  it('opens retrieval evidence through its logical document instead of its asset', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'What is the refund policy?',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: {
            documentId: 'asset-1',
            documentName: 'refund-policy.txt',
            documentRevision: 2,
            logicalDocumentId: 'document-1',
            score: 0.0005295,
            text: 'Refunds are available within 30 days.',
          },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.click(screen.getByRole('button', { name: /What is the refund policy\?/ }))

    expect(
      screen.getByRole('link', { name: 'knowledgeRetrieval.retrievalTest.open' }),
    ).toHaveAttribute('href', '/datasets/new/space-1/documents/document-1?revision=2&chunk=chunk-1')
    expect(screen.getByText('refund-policy.txt')).toBeInTheDocument()
    expect(screen.getByText('<0.01')).toBeInTheDocument()
    expect(
      screen.getByText('knowledgeRetrieval.retrievalTest.revision:{"revision":"2"}'),
    ).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/one-cited-document-was-deleted
  it('keeps a trace visible when one document is deleted and marks only that evidence unavailable', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'Compare all three sources',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: {
            availability: 'available',
            logicalDocumentId: 'document-1',
            text: 'First available passage.',
            title: 'First source',
          },
          name: 'node-1',
          path: '/queries/trace-1/evidence/node-1',
          resourceType: 'node',
          targetId: 'node-1',
        },
        {
          kind: 'resource',
          metadata: {
            availability: 'unavailable',
            text: 'Evidence deleted or unavailable',
            unavailableReason: 'document-deleted-or-unavailable',
          },
          name: 'node-2',
          path: '/queries/trace-1/evidence/node-2',
          resourceType: 'node',
          targetId: 'node-2',
        },
        {
          kind: 'resource',
          metadata: {
            availability: 'available',
            logicalDocumentId: 'document-3',
            text: 'Third available passage.',
            title: 'Third source',
          },
          name: 'node-3',
          path: '/queries/trace-1/evidence/node-3',
          resourceType: 'node',
          targetId: 'node-3',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })

    await renderPage()
    await user.click(screen.getByRole('button', { name: /Compare all three sources/ }))

    expect(screen.getByText('First available passage.')).toBeInTheDocument()
    expect(screen.getByText('Third available passage.')).toBeInTheDocument()
    expect(
      screen.getByText('knowledgeSpace.qualityPage.evaluation.evidenceUnavailable'),
    ).toBeInTheDocument()
    expect(screen.queryByText('Evidence deleted or unavailable')).not.toBeInTheDocument()
    expect(
      screen.getAllByRole('link', { name: 'knowledgeRetrieval.retrievalTest.open' }),
    ).toHaveLength(2)
  })

  it('shows the full chunk and opens its source when the revision is unavailable', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'How are issues tracked?',
        scores: {},
        stages: [],
      },
    ]
    const evidenceText =
      'This is the complete issue tracking chunk, including the problem description, severity, resolution status, resolution time, and resolution details.'
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: {
            documentName: 'Issue Tracking Log',
            logicalDocumentId: 'document-1',
            score: 0.74,
            text: evidenceText,
          },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })

    await renderPage()
    await user.click(screen.getByRole('button', { name: /How are issues tracked\?/ }))

    expect(screen.getByText(evidenceText)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'share.chat.expand' })).not.toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'knowledgeRetrieval.retrievalTest.open' }),
    ).toHaveAttribute('href', '/datasets/new/space-1/documents/document-1?chunk=chunk-1')
  })

  it('resolves an asset-only evidence source before opening it', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'How are issues tracked?',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: {
            documentId: 'asset-1',
            documentName: 'Issue Tracking Log',
            documentVersion: 1,
            score: 0.74,
            text: 'Issues are recorded in the tracking log.',
          },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })

    await renderPage()
    await user.click(screen.getByRole('button', { name: /How are issues tracked\?/ }))
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.open' }))

    await waitFor(() =>
      expect(navigation.router.push).toHaveBeenCalledWith(
        '/datasets/new/space-1/documents/document-1?revision=1&chunk=chunk-1',
      ),
    )
    expect(apiMock.resolveDocumentReference).toHaveBeenCalledOnce()
    expect(apiMock.resolveDocumentReference).toHaveBeenCalledWith({
      params: { control_space_id: 'space-1' },
      query: {
        document_asset_id: 'asset-1',
        document_asset_version: 1,
      },
    })
  })

  // spec: knowledge-retrieval/the-source-document-cannot-be-resolved
  it('preserves the server reason when opening asset-only evidence fails', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    apiMock.resolveDocumentReference.mockRejectedValueOnce(
      new Error('Document access has been revoked'),
    )
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'How are issues tracked?',
        scores: {},
        stages: [],
      },
    ]
    apiMock.evidence = {
      data: [
        {
          kind: 'resource',
          metadata: {
            documentId: 'asset-1',
            documentName: 'Issue Tracking Log',
            documentVersion: 1,
            score: 0.74,
            text: 'Issues are recorded in the tracking log.',
          },
          name: 'chunk-1',
          path: '/queries/trace-1/evidence/chunk-1',
          resourceType: 'node',
          targetId: 'chunk-1',
        },
      ],
    }
    const user = userEvent.setup({ delay: null })

    await renderPage()
    await user.click(screen.getByRole('button', { name: /How are issues tracked\?/ }))
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.open' }))

    await waitFor(() =>
      expect(errorToast).toHaveBeenCalledExactlyOnceWith('Document access has been revoked'),
    )
    expect(navigation.router.push).not.toHaveBeenCalled()
  })

  // spec: knowledge-retrieval/a-run-fails
  // spec: knowledge-retrieval/read-a-record-row
  it('keeps a failed run in Records and renders the failure inline', async () => {
    apiMock.streamQuery.mockRejectedValueOnce(new Error('provider timed out'))
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Why did this fail?',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'knowledgeRetrieval.retrievalTest.failedTitle',
    )
    expect(screen.getAllByText('Why did this fail?')).toHaveLength(2)
    expect(screen.getByText('provider timed out')).toBeInTheDocument()
  })

  it('restores a historical failed trace with its query and retry action', async () => {
    apiMock.traces = [
      {
        completed: false,
        created_at: '2026-07-29T00:00:00.000Z',
        duration_ms: 30_000,
        id: 'trace-failed',
        mode: 'fast',
        profile: {},
        query: 'Why did historical retrieval fail?',
        result_count: 0,
        scores: {},
        stages: [{ name: 'query.generate', status: 'error' }],
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?trace=trace-failed' })

    expect(
      await screen.findByDisplayValue('Why did historical retrieval fail?'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('knowledgeRetrieval.retrievalTest.failedAfter:{"duration":"30s"}'),
    ).toBeInTheDocument()
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('knowledgeRetrieval.retrievalTest.failedTitle')
    expect(alert).toHaveTextContent('knowledgeRetrieval.retrievalTest.failedDescription')

    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.retry' }))

    expect(apiMock.queryAdmission).toHaveBeenCalledWith(
      expect.objectContaining({
        body: { mode: 'fast', query: 'Why did historical retrieval fail?' },
      }),
    )
    expect(apiMock.streamQuery).toHaveBeenCalledOnce()
  })

  // spec: knowledge-retrieval/fast-returns-chunks-without-an-answer
  // spec: knowledge-retrieval/read-a-record-row
  it('keeps a completed trace selected with its persisted chunk and duration summary', async () => {
    apiMock.streamQuery.mockImplementationOnce(
      async ({ onEvent }: { onEvent: (event: Record<string, unknown>) => void }) => {
        onEvent({ data: { trace_id: 'trace-1' }, event: 'completed' })
      },
    )
    apiMock.refetchTraces.mockImplementationOnce(async () => {
      apiMock.traces = [
        {
          completed: true,
          created_at: new Date().toISOString(),
          duration_ms: 1250,
          id: 'trace-1',
          mode: 'fast',
          profile: {},
          query: 'What is the retention window?',
          result_count: 4,
          scores: {},
          stages: [],
        },
      ]
      return {
        data: { pageParams: [null], pages: [{ data: apiMock.traces, next_cursor: null }] },
      }
    })
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'What is the retention window?',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    await waitFor(() =>
      expect(
        screen.getByRole('button', { name: /What is the retention window\?/ }),
      ).toHaveAttribute('aria-pressed', 'true'),
    )
    const record = screen.getByRole('button', { name: /What is the retention window\?/ })
    expect(
      within(record).getByText(
        'knowledgeRetrieval.retrievalTest.recordSummary:{"count":4,"duration":"1.3s"}',
      ),
    ).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/a-run-fails
  it('renders the readable message from a structured retrieval error', async () => {
    apiMock.streamQuery.mockRejectedValueOnce(
      new Response(
        JSON.stringify({
          code: 'RETRIEVAL_DELETION_IN_PROGRESS',
          error: 'Knowledge space retrieval is unavailable while deletion is in progress',
        }),
        { status: 409 },
      ),
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Can I search now?',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      'Knowledge space retrieval is unavailable while deletion is in progress',
    )
    expect(alert).not.toHaveTextContent('RETRIEVAL_DELETION_IN_PROGRESS')
    expect(
      screen.getByText('knowledgeRetrieval.retrievalTest.failedAfter:{"duration":"0s"}'),
    ).toBeInTheDocument()
  })

  // spec: knowledge-retrieval/a-run-takes-a-long-time
  it('locks the composer and announces a stalled fast run', async () => {
    apiMock.streamQuery.mockImplementationOnce(
      ({ signal }: { signal?: AbortSignal }) =>
        new Promise<void>((_resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'))
          })
        }),
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    const queryInput = screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder')
    await user.type(queryInput, 'A query that never completes')
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    expect(queryInput).toBeDisabled()
    expect(
      screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }),
    ).toBeDisabled()
    expect(
      screen.queryByRole('button', { name: 'knowledgeRetrieval.retrievalTest.cancel' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: 'knowledgeRetrieval.retrievalTest.quality' }),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-retrieval/a-run-returns-no-chunk
  // spec: knowledge-retrieval/query-a-knowledge-base-with-nothing-published
  it('maps an empty unpublished knowledge space to the designed no-results state', async () => {
    apiMock.streamQuery.mockRejectedValueOnce(
      new Response('Published runtime snapshot unavailable', { status: 503 }),
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Anything here?',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    expect(
      await screen.findByText('knowledgeRetrieval.retrievalTest.noChunksTitle'),
    ).toBeInTheDocument()
    expect(
      screen.queryByText('knowledgeRetrieval.retrievalTest.failedTitle'),
    ).not.toBeInTheDocument()
    expect(screen.getAllByText('Anything here?')).toHaveLength(2)
    expect(
      screen.queryByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.makeBadCase',
      }),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-retrieval/the-result-has-no-saved-single-query-record
  it('does not guess a trace id for a trace-less local run', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: new Date().toISOString(),
        id: 'different-trace',
        mode: 'fast',
        profile: {},
        query: 'Repeated question',
        scores: {},
        stages: [],
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'Repeated question',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))

    expect(
      screen.queryByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.makeBadCase',
      }),
    ).not.toBeInTheDocument()
    expect(apiMock.createBadCase).not.toHaveBeenCalled()
  })

  // spec: knowledge-retrieval/select-another-record-during-an-upload
  it('drops an image upload that resolves after another record was selected', async () => {
    const createObjectUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:query-image')
    let resolveUpload: (value: { id: string }) => void = () => undefined
    apiMock.uploadFile.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveUpload = resolve
        }),
    )
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-30T00:00:00.000Z',
        id: 'trace-a',
        mode: 'fast',
        profile: {},
        query: 'What does this diagram show?',
        scores: {},
        stages: [],
      },
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-b',
        mode: 'fast',
        profile: {},
        query: 'What is the refund policy?',
        scores: {},
        stages: [],
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.upload(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.addImages'),
      new File(['diagram'], 'diagram.png', { type: 'image/png' }),
    )
    await user.click(screen.getByRole('button', { name: /What is the refund policy\?/ }))
    await act(async () => resolveUpload({ id: 'upload-image-a' }))

    expect(screen.queryByRole('img', { name: 'diagram.png' })).not.toBeInTheDocument()
    expect(createObjectUrl).toHaveBeenCalledOnce()
    expect(apiMock.uploadFile.mock.calls[0]?.[1].signal.aborted).toBe(true)
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))
    await waitFor(() =>
      expect(apiMock.queryAdmission).toHaveBeenCalledWith({
        body: { mode: 'fast', query: 'What is the refund policy?' },
        params: { control_space_id: 'space-1' },
      }),
    )
    createObjectUrl.mockRestore()
  })

  it('reports transferred bytes as a percentage while a query image uploads', async () => {
    const createObjectUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:query-image')
    let resolveUpload: (value: { id: string }) => void = () => undefined
    apiMock.uploadFile.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveUpload = resolve
        }),
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()

    await user.upload(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.addImages'),
      new File(['diagram'], 'diagram.png', { type: 'image/png' }),
    )
    const progress = screen.getByRole('progressbar')
    expect(progress).toHaveAttribute('aria-valuenow', '0')
    const { onUploadProgress } = apiMock.uploadFile.mock.calls[0]![1].context
    act(() => onUploadProgress({ loaded: 449, total: 1000 }))
    expect(progress).toHaveAttribute('aria-valuenow', '45')
    act(() => onUploadProgress({ loaded: 0, total: 0 }))
    expect(progress).toHaveAttribute('aria-valuenow', '45')
    act(() => onUploadProgress({ loaded: 1000, total: 1000 }))
    expect(progress).toHaveAttribute('aria-valuenow', '100')
    await act(async () => resolveUpload({ id: 'upload-image-a' }))
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    createObjectUrl.mockRestore()
  })

  it('does not let the composer shortcut run while query images are uploading', async () => {
    const createObjectUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:query-image')
    let resolveUpload: (value: { id: string }) => void = () => undefined
    apiMock.uploadFile.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveUpload = resolve
        }),
    )
    const user = userEvent.setup({ delay: null })
    await renderPage()
    const queryInput = screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder')

    await user.type(queryInput, 'What does this diagram show?')
    await user.upload(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.addImages'),
      new File(['diagram'], 'diagram.png', { type: 'image/png' }),
    )
    expect(
      screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }),
    ).toBeDisabled()
    await user.click(queryInput)
    await user.keyboard('{Control>}{Enter}{/Control}')
    expect(apiMock.queryAdmission).not.toHaveBeenCalled()

    await act(async () => resolveUpload({ id: 'upload-image-1' }))
    await screen.findByRole('img', { name: 'diagram.png' })
    await user.click(queryInput)
    await user.keyboard('{Control>}{Enter}{/Control}')
    await waitFor(() =>
      expect(apiMock.queryAdmission).toHaveBeenCalledWith({
        body: {
          mode: 'fast',
          query: 'What does this diagram show?',
          queryImages: [{ uploadFileId: 'upload-image-1' }],
        },
        params: { control_space_id: 'space-1' },
      }),
    )
    createObjectUrl.mockRestore()
  })

  // spec: knowledge-retrieval/reopen-a-record-that-had-an-image
  it('keeps query images attached to their run and restores them when the record is reselected', async () => {
    const createObjectUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:query-image')
    const revokeObjectUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    apiMock.streamQuery.mockImplementationOnce(
      async ({ onEvent }: { onEvent: (event: Record<string, unknown>) => void }) => {
        onEvent({ data: { trace_id: 'trace-2' }, event: 'completed' })
      },
    )
    apiMock.refetchTraces.mockImplementationOnce(async () => {
      apiMock.traces = [
        {
          completed: true,
          created_at: '2026-07-30T00:00:00.000Z',
          duration_ms: 1250,
          id: 'trace-2',
          mode: 'fast',
          profile: {},
          query: 'What does this diagram show?',
          result_count: 4,
          scores: {},
          stages: [],
        },
        {
          completed: true,
          created_at: '2026-07-29T00:00:00.000Z',
          id: 'trace-1',
          mode: 'fast',
          profile: {},
          query: 'What is the refund policy?',
          scores: {},
          stages: [],
        },
      ]
      return {
        data: { pageParams: [null], pages: [{ data: apiMock.traces, next_cursor: null }] },
      }
    })
    const user = userEvent.setup({ delay: null })
    const rendered = await renderPage()

    await user.upload(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.addImages'),
      new File(['diagram'], 'diagram.png', { type: 'image/png' }),
    )
    await screen.findByRole('img', { name: 'diagram.png' })
    await user.type(
      screen.getByLabelText('knowledgeRetrieval.retrievalTest.queryPlaceholder'),
      'What does this diagram show?',
    )
    await user.click(screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.run' }))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /What does this diagram show\?/ })).toHaveAttribute(
        'aria-pressed',
        'true',
      ),
    )

    // The composer keeps the image and the result panel shows what the run was asked with.
    expect(screen.getAllByRole('img', { name: 'diagram.png' })).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: /What does this diagram show\?/ }))
    expect(screen.getAllByRole('img', { name: 'diagram.png' })).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: /What is the refund policy\?/ }))
    expect(screen.queryByRole('img', { name: 'diagram.png' })).not.toBeInTheDocument()
    expect(revokeObjectUrl).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: /What does this diagram show\?/ }))
    expect(screen.getAllByRole('img', { name: 'diagram.png' })).toHaveLength(2)

    rendered.unmount()
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:query-image')
    createObjectUrl.mockRestore()
    revokeObjectUrl.mockRestore()
  })

  // spec: knowledge-retrieval/reopen-a-record-that-had-an-image
  it('shows persisted query images for history records and restores them into the composer', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-30T00:00:00.000Z',
        duration_ms: 900,
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'What does this diagram show?',
        query_images: [
          {
            byte_size: 2048,
            mime_type: 'image/png',
            name: 'diagram.png',
            preview_url: 'https://files.example.test/diagram.png?sign=1',
            upload_file_id: 'upload-image-1',
          },
          {
            byte_size: 512,
            mime_type: 'image/png',
            name: null,
            preview_url: null,
            upload_file_id: 'upload-image-2',
          },
        ],
        result_count: 2,
        scores: {},
        stages: [],
      },
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-0',
        mode: 'fast',
        profile: {},
        query: 'text only',
        scores: {},
        stages: [],
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage()

    // The newest record is selected on load: composer and result panel both show its images,
    // a persisted image whose file is gone falls back to a labelled placeholder.
    const previews = screen.getAllByRole('img', { name: 'diagram.png' })
    expect(previews).toHaveLength(2)
    for (const preview of previews)
      expect(preview).toHaveAttribute('src', 'https://files.example.test/diagram.png?sign=1')
    expect(screen.getAllByRole('img', { name: 'upload-image-2' })).toHaveLength(2)
    const record = screen.getByRole('button', { name: /What does this diagram show\?/ })
    expect(
      within(record).getByRole('img', { name: 'knowledgeRetrieval.retrievalTest.queryImages' }),
    ).toHaveTextContent('2')

    await user.click(screen.getByRole('button', { name: /text only/ }))
    expect(screen.queryByRole('img', { name: 'diagram.png' })).not.toBeInTheDocument()

    await user.click(record)
    expect(screen.getAllByRole('img', { name: 'diagram.png' })).toHaveLength(2)

    // Editing the composer detaches it from the record without touching the record itself.
    await user.click(
      screen.getByRole('button', {
        name: 'knowledgeRetrieval.retrievalTest.removeImage:{"name":"diagram.png"}',
      }),
    )
    expect(screen.getAllByRole('img', { name: 'diagram.png' })).toHaveLength(1)
    expect(
      within(record).getByRole('img', { name: 'knowledgeRetrieval.retrievalTest.queryImages' }),
    ).toHaveTextContent('2')
  })

  // spec: knowledge-retrieval/the-record-was-flagged-in-the-meantime
  it('does not offer to flag a trace that already has an unresolved bad case', async () => {
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        open_bad_case_id: 'bad-case-open',
        profile: {},
        query: 'Why did retrieval miss the refund exception?',
        scores: {},
        stages: [],
      },
    ]
    await renderPage({ searchParams: '?trace=trace-1' })

    expect(
      await screen.findByText('knowledgeRetrieval.retrievalTest.savedBadCase'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'knowledgeRetrieval.retrievalTest.viewInQuality' }),
    ).toHaveAttribute('href', '/datasets/new/space-1/quality?tab=bad-cases')
    expect(
      screen.queryByRole('button', { name: 'knowledgeRetrieval.retrievalTest.makeBadCase' }),
    ).not.toBeInTheDocument()
  })

  // spec: knowledge-quality/flag-the-same-record-twice
  // spec: knowledge-retrieval/the-record-was-flagged-in-the-meantime
  it('treats a conflict on flagging as the trace already being an open bad case', async () => {
    apiMock.createBadCase.mockRejectedValueOnce(
      createHttpError(new Response(null, { status: 409 })),
    )
    apiMock.traces = [
      {
        completed: true,
        created_at: '2026-07-29T00:00:00.000Z',
        id: 'trace-1',
        mode: 'fast',
        profile: {},
        query: 'Why did retrieval miss the refund exception?',
        scores: {},
        stages: [],
      },
    ]
    const user = userEvent.setup({ delay: null })
    await renderPage({ searchParams: '?trace=trace-1' })

    await user.click(
      screen.getByRole('button', { name: 'knowledgeRetrieval.retrievalTest.makeBadCase' }),
    )
    await user.click(
      await screen.findByRole('menuitem', {
        name: 'knowledgeSpace.qualityPage.reasonValues.lowScore',
      }),
    )

    expect(
      await screen.findByText('knowledgeRetrieval.retrievalTest.savedBadCase'),
    ).toBeInTheDocument()
    expect(apiMock.refetchTraces).toHaveBeenCalled()
    expect(
      screen.queryByRole('button', { name: 'knowledgeRetrieval.retrievalTest.makeBadCase' }),
    ).not.toBeInTheDocument()
  })
})
