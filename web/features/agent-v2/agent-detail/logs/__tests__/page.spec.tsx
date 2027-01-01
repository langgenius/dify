import type {
  AgentLogListResponse,
  AgentLogMessageListResponse,
  AgentLogSourceListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import { ORPCError } from '@orpc/client'
import { QueryClient } from '@tanstack/react-query'
import { render as renderWithoutRouter, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { initialWorkspaceSummary } from '@/context/app-context-defaults'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createDeferred } from '@/test/deferred'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createRouterTestRenderer } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { AgentLogsPage } from '../page'

const render = createRouterTestRenderer(renderWithoutRouter)

const mocks = vi.hoisted(() => ({
  logsQueryFn: vi.fn(),
  logSourcesQueryFn: vi.fn(),
  messagesQueryFn: vi.fn(),
  messageDetail: vi.fn(),
  nativeCalls: vi.fn(),
  messageCalls: vi.fn(),
  feedbackMutationFn: vi.fn(),
}))

vi.mock('@/hooks/use-timestamp', () => ({
  default: () => ({
    formatTime: (value: number) => `formatted-${value}`,
  }),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.summary.get': () => initialWorkspaceSummary,
      'systemFeatures.get': async () =>
        createSystemFeaturesFixture({ deployment_edition: 'COMMUNITY' }),
      'agent.byAgentId.get': () => createAgentFixture(),
      'agent.byAgentId.logs.get': mocks.logsQueryFn,
      'agent.byAgentId.logSources.get': mocks.logSourcesQueryFn,
      'agent.byAgentId.logs.agentCalls.bySourceCallId.get': mocks.nativeCalls,
      'agent.byAgentId.logs.byConversationId.messages.byMessageId.agentCalls.get':
        mocks.messageCalls,
      'agent.byAgentId.logs.byConversationId.messages.get': mocks.messagesQueryFn,
      'agent.byAgentId.messages.byMessageId.get': mocks.messageDetail,
      'agent.byAgentId.traceRuns.byMessageId.get': async () => ({
        status: 'not_collected',
        source_kind: 'message',
        source_id: 'message-1',
      }),
      'apps.byAppId.traceRuns.bySourceKind.bySourceId.get': async () => ({
        status: 'not_collected',
        source_kind: 'workflow',
        source_id: 'message-1',
      }),
      'agent.byAgentId.feedbacks.post': mocks.feedbackMutationFn,
    }),
  }
})

const emptyLogsResponse: AgentLogListResponse = {
  data: [],
  has_more: false,
  limit: 10,
  page: 1,
  total: 0,
}

const populatedLogsResponse: AgentLogListResponse = {
  data: [
    {
      conversation_id: 'conversation-1',
      created_at: 1781660000,
      end_user_id: 'end-user-1',
      id: 'log-1',
      is_sub_agent: false,
      message_count: 3,
      operation_rate: null,
      source: {
        app_icon: '📙',
        app_icon_background: '#FFF4ED',
        app_icon_type: 'emoji',
        app_id: 'webapp-app-id',
        app_name: 'Book Translation',
        id: 'webapp:webapp-app-id',
        type: 'webapp',
      },
      status: 'success',
      title: 'Previous conversation',
      unread: false,
      updated_at: 1781661000,
      user_rate: null,
    },
  ],
  has_more: false,
  limit: 10,
  page: 1,
  total: 1,
}

const workflowLogsResponse: AgentLogListResponse = {
  data: [
    {
      conversation_id: 'execution-1',
      created_at: 1781660000,
      end_user_id: 'end-user-1',
      id: 'execution-1',
      is_sub_agent: false,
      message_count: 1,
      operation_rate: null,
      source: {
        app_icon: '🖌',
        app_icon_background: '#EEF4FF',
        app_icon_type: 'emoji',
        app_id: 'workflow-app-id',
        app_name: 'SVG Logo Design',
        id: 'workflow:workflow-app-id:workflow-id:v3:agent-node-id',
        node_id: 'agent-node-id',
        type: 'workflow',
        workflow_id: 'workflow-id',
        workflow_version: 'v3',
      },
      status: 'success',
      title: 'Workflow agent execution',
      unread: false,
      updated_at: 1781661000,
      user_rate: null,
    },
  ],
  has_more: false,
  limit: 10,
  page: 1,
  total: 1,
}

const logSourcesResponse: AgentLogSourceListResponse = {
  data: [],
  groups: [
    {
      label: 'Webapp',
      type: 'webapp',
      sources: [
        {
          app_icon: '📙',
          app_icon_background: '#FFF4ED',
          app_icon_type: 'emoji',
          app_id: 'webapp-app-id',
          app_name: 'Book Translation',
          id: 'webapp:webapp-app-id',
          type: 'webapp',
        },
      ],
    },
    {
      label: 'Workflow',
      type: 'workflow',
      sources: [
        {
          app_icon: '🖌',
          app_icon_background: '#EEF4FF',
          app_icon_type: 'emoji',
          app_id: 'workflow-app-id',
          app_name: 'SVG Logo Design',
          id: 'workflow:workflow-app-id:workflow-id:v3:agent-node-id',
          node_id: 'agent-node-id',
          type: 'workflow',
          workflow_id: 'workflow-id',
          workflow_version: 'v3',
        },
      ],
    },
  ],
}

const messagesResponse: AgentLogMessageListResponse = {
  data: [
    {
      answer: 'Translated chapter summary',
      answer_tokens: 12,
      conversation_id: 'conversation-1',
      created_at: 1781660001,
      currency: 'USD',
      error: null,
      from_account_id: null,
      from_end_user_id: 'end-user-1',
      feedback_enabled: true,
      feedbacks: [],
      id: 'message-1',
      latency: 1.234,
      message_id: 'message-1',
      message_tokens: 8,
      query: 'Translate this chapter',
      status: 'success',
      total_price: '0.001',
      total_tokens: 20,
      updated_at: 1781660002,
    },
  ],
  has_more: false,
  limit: 100,
  page: 1,
  total: 1,
}

const renderPage = (agentId = 'agent-1', searchParams = '', timezone = 'UTC') => {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  })
  queryClient.setQueryData(
    consoleQuery.systemFeatures.get.queryKey(),
    createSystemFeaturesFixture({ deployment_edition: 'COMMUNITY' }),
  )
  seedAccountProfileQuery(queryClient, { timezone })
  queryClient.setQueryDefaults(consoleQuery.account.profile.get.queryKey(), { staleTime: Infinity })

  const { wrapper: UrlState } = createNuqsTestWrapper({ searchParams })

  const page = (agentId: string) => (
    <QueryClientTestProvider queryClient={queryClient}>
      <UrlState>
        <AgentLogsPage agentId={agentId} />
      </UrlState>
    </QueryClientTestProvider>
  )
  const { rerender } = render(page(agentId))

  return Object.assign(queryClient, {
    switchAgent: (nextAgentId: string) => rerender(page(nextAgentId)),
  })
}

const getLatestLogsQueryInput = () => {
  const latestCall = mocks.logsQueryFn.mock.calls.at(-1)

  if (!latestCall) throw new Error('Expected a logs request')

  return latestCall[0]
}

describe('AgentLogsPage', () => {
  beforeEach(() => {
    // The rolling date range is part of the query key and changes at each minute boundary.
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.resetAllMocks()
    mocks.logsQueryFn.mockResolvedValue(emptyLogsResponse)
    mocks.logSourcesQueryFn.mockResolvedValue(logSourcesResponse)
    mocks.messagesQueryFn.mockResolvedValue(messagesResponse)
    mocks.messageCalls.mockResolvedValue({ page: { items: [] } })
    mocks.feedbackMutationFn.mockResolvedValue({ result: 'success' })
  })

  // spec: agent-v2-conversation-runtime/return-to-the-immediate-caller
  it.each(['agent_app', 'native_agent', 'workflow', 'withheld', 'unrelated'] as const)(
    'links only the selected delegated message to its authorized caller (%s)',
    async (surface) => {
      const agentId = '019a0000-0000-7000-8000-000000000100'
      const conversationId = '019a0000-0000-7000-8000-000000000101'
      const messageId = '019a0000-0000-7000-8000-000000000102'
      const parentId = '019a0000-0000-7000-8000-000000000103'
      const recordId = '019a0000-0000-7000-8000-000000000104'
      const turnId = '019a0000-0000-7000-8000-000000000105'
      mocks.logsQueryFn.mockResolvedValue({
        ...populatedLogsResponse,
        data: [
          {
            ...populatedLogsResponse.data[0],
            conversation_id: conversationId,
            is_sub_agent: true,
            caller_agent_name: 'Reviewer',
          },
        ],
      })
      mocks.messagesQueryFn.mockResolvedValue({
        ...messagesResponse,
        data: [
          {
            ...messagesResponse.data[0],
            id: messageId,
            message_id: messageId,
            conversation_id: conversationId,
          },
        ],
      })
      mocks.nativeCalls.mockResolvedValue({
        target_execution: {
          agent_id: agentId,
          conversation_id: conversationId,
          message_id: messageId,
        },
        page: { items: [] },
        caller_location:
          surface === 'withheld'
            ? undefined
            : surface === 'workflow'
              ? {
                  surface,
                  app_id: parentId,
                  workflow_run_id: recordId,
                  node_execution_id: turnId,
                  call_id: messageId,
                }
              : {
                  surface: surface === 'unrelated' ? 'agent_app' : surface,
                  agent_id: parentId,
                  conversation_id: recordId,
                  message_id: turnId,
                  call_id: surface === 'unrelated' ? recordId : messageId,
                },
      })
      renderPage(agentId, `?conversation_id=${conversationId}&message_id=${messageId}`)
      const panel = within(await screen.findByRole('dialog'))
      expect(await panel.findByText(/agentV2.agentDetail.logs.table.calledBy/)).toBeVisible()
      await waitFor(() =>
        expect(mocks.nativeCalls).toHaveBeenCalledWith({
          params: { agent_id: agentId, source_call_id: messageId },
          query: { historical: false, limit: 100 },
        }),
      )
      const expected = {
        withheld: undefined,
        unrelated: undefined,
        workflow: `/app/${parentId}/logs?workflow_run_id=${recordId}&node_execution_id=${turnId}&call_id=${messageId}`,
        agent_app: `/agents/${parentId}/logs?conversation_id=${recordId}&message_id=${turnId}&surface=agent_app`,
        native_agent: `/agents/${parentId}/logs?conversation_id=${recordId}&message_id=${turnId}`,
      }
      await waitFor(() =>
        expect(panel.queryByRole('link', { name: /calledBy/ })?.getAttribute('href')).toBe(
          expected[surface],
        ),
      )
    },
  )

  // spec: agent-v2-conversation-runtime/return-to-the-immediate-caller
  it('finds an off-page caller during the first occurrence of a repeated hour', async () => {
    const conversation_id = '019a0000-0000-7000-8000-000000000101'
    const message_id = '019a0000-0000-7000-8000-000000000201'
    const created_at = Date.parse('2026-11-01T05:20:00Z') / 1000
    mocks.messagesQueryFn.mockResolvedValue({
      ...messagesResponse,
      data: [{ ...messagesResponse.data[0], conversation_id, message_id, created_at }],
    })
    mocks.nativeCalls.mockResolvedValue({
      target_execution: { agent_id: 'agent-1', conversation_id, message_id },
      page: { items: [] },
    })
    mocks.logsQueryFn.mockResolvedValueOnce(emptyLogsResponse).mockResolvedValue({
      ...populatedLogsResponse,
      data: [
        {
          ...populatedLogsResponse.data[0],
          conversation_id,
          is_sub_agent: true,
          caller_agent_name: 'Reviewer',
        },
      ],
    })
    renderPage(
      'agent-1',
      `?conversation_id=${conversation_id}&message_id=${message_id}`,
      'America/New_York',
    )
    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText(/agentV2.agentDetail.logs.table.calledBy/)).toBeVisible()
    expect(getLatestLogsQueryInput().query).toMatchObject({
      sources: ['webapp'],
      start: '2026-11-01 00:59',
      end: '2026-11-01 01:00',
    })
  })

  // spec: agent-v2-conversation-runtime/return-to-the-immediate-caller
  it.each(['list', 'lookup'])(
    'keeps the caller generic and unlinked when the %s is forbidden',
    async (denied) => {
      const conversation_id = '019a0000-0000-7000-8000-000000000101'
      const message_id = '019a0000-0000-7000-8000-000000000201'
      if (denied === 'lookup') mocks.logsQueryFn.mockResolvedValueOnce(populatedLogsResponse)
      mocks.logsQueryFn.mockRejectedValue(new ORPCError('FORBIDDEN', { status: 403 }))
      mocks.messagesQueryFn.mockResolvedValue({
        ...messagesResponse,
        data: [{ ...messagesResponse.data[0], conversation_id, message_id }],
      })
      mocks.nativeCalls.mockResolvedValue({
        target_execution: { agent_id: 'agent-1', conversation_id, message_id },
        page: { items: [] },
        caller_location: {
          surface: 'agent_app',
          agent_id: '019a0000-0000-7000-8000-000000000103',
          conversation_id: '019a0000-0000-7000-8000-000000000104',
          message_id: '019a0000-0000-7000-8000-000000000105',
          call_id: message_id,
        },
      })
      renderPage('agent-1', `?conversation_id=${conversation_id}&message_id=${message_id}`)
      const dialog = within(await screen.findByRole('dialog'))
      expect(await dialog.findByText('Translated chapter summary')).toBeVisible()
      await waitFor(() =>
        expect(mocks.logsQueryFn).toHaveBeenCalledTimes(denied === 'lookup' ? 2 : 1),
      )
      const genericCaller = 'agentV2.agentDetail.logs.table.subagent'
      expect(dialog.getByRole('heading', { name: genericCaller })).toBeInTheDocument()
      expect(await dialog.findByText(genericCaller, { ignore: 'h2' })).toBeVisible()
      expect(dialog.queryByRole('link')).not.toBeInTheDocument()
    },
  )

  // spec: agent-v2-conversation-runtime/return-to-the-immediate-caller
  it.each([
    [403, 'agentV2.subagentCalls.permissionDenied'],
    [404, 'agentV2.agentDetail.logs.empty'],
    [200, 'agentV2.agentDetail.logs.empty'],
  ] as const)(
    'does not query debugger messages without a readable parent handoff (%s)',
    async (status, label) => {
      const agent_id = '019a0000-0000-7000-8000-000000000100'
      const conversation_id = '019a0000-0000-7000-8000-000000000101'
      const message_id = '019a0000-0000-7000-8000-000000000201'
      if (status !== 200)
        mocks.messageCalls.mockRejectedValue(new ORPCError('UNAVAILABLE', { status }))
      renderPage(
        agent_id,
        `?conversation_id=${conversation_id}&message_id=${message_id}&surface=agent_app`,
      )
      const dialog = within(await screen.findByRole('dialog'))
      expect(await dialog.findByText(label)).toBeVisible()
      expect(mocks.messageCalls).toHaveBeenCalledExactlyOnceWith({
        params: { agent_id, conversation_id, message_id },
        query: { historical: false, limit: 100 },
      })
      expect(mocks.messagesQueryFn).toHaveBeenCalledExactlyOnceWith({
        params: { agent_id, conversation_id },
        query: expect.objectContaining({ sources: ['webapp'] }),
      })
      expect(dialog.queryByText('Translated chapter summary')).not.toBeInTheDocument()
    },
  )

  async function openLongConversation(
    hint: 'valid' | 'wrong conversation' | 'stale position' | 'unavailable',
    targetPage = hint === 'valid' ? 9 : 2,
  ) {
    const agentId = '019a0000-0000-7000-8000-000000000100'
    const conversationId = '019a0000-0000-7000-8000-000000000101'
    const messageId = '019a0000-0000-7000-8000-000000000201'
    if (hint === 'unavailable') mocks.messageDetail.mockRejectedValue(new ORPCError('FORBIDDEN'))
    else
      mocks.messageDetail.mockResolvedValue({
        id: messageId,
        conversation_id: hint === 'wrong conversation' ? agentId : conversationId,
        created_at: 1797821100,
        answer: 'Unfiltered detail',
      })
    const pages: number[] = []
    mocks.messagesQueryFn.mockImplementation(({ query }) => {
      if (query.end) return { ...messagesResponse, total: 812 }
      const page = query.page
      pages.push(page)
      const id = page === targetPage ? messageId : `other-${page}`
      return {
        ...messagesResponse,
        total: 1000,
        page,
        has_more: page < 10,
        data: [
          {
            ...messagesResponse.data[0],
            conversation_id: conversationId,
            id,
            message_id: id,
            answer: id === messageId ? 'Bookmarked answer' : `Page ${page}`,
          },
        ],
      }
    })
    renderPage(
      agentId,
      `?conversation_id=${conversationId}&message_id=${messageId}&surface=agent_app`,
    )
    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText('Bookmarked answer')).toBeVisible()
    expect(dialog.queryByText('Unfiltered detail')).not.toBeInTheDocument()

    expect(mocks.messageDetail).toHaveBeenCalledExactlyOnceWith({
      params: { agent_id: agentId, message_id: messageId },
    })
    for (const [{ query }] of mocks.messagesQueryFn.mock.calls)
      expect(query.sources).toEqual(['webapp'])
    return { dialog, pages }
  }

  // spec: agent-v2-conversation-runtime/locate-an-authorized-target-message
  it('opens the bookmarked page of a long log and can load both neighboring pages', async () => {
    const { dialog, pages } = await openLongConversation('valid')
    expect(mocks.messagesQueryFn).toHaveBeenCalledWith(
      expect.objectContaining({
        query: expect.objectContaining({ end: '2026-12-21 02:45', limit: 1 }),
      }),
    )
    expect(pages).toEqual([1, 9])
    const user = userEvent.setup()
    await user.click(dialog.getByRole('button', { name: /pagination.previous/ }))
    expect(await dialog.findByText('Page 8')).toBeVisible()
    await user.click(dialog.getByRole('button', { name: /loadMore/ }))
    expect(await dialog.findByText('Page 10')).toBeVisible()
  })

  // spec: agent-v2-conversation-runtime/locate-an-authorized-target-message
  it.each(['valid', 'stale position'] as const)(
    'does not wait for or repeatedly restart a slow log list when the bookmark hint is %s',
    async (hint) => {
      const list = createDeferred<AgentLogListResponse>()
      mocks.logsQueryFn.mockReturnValue(list.promise)
      const { pages } = await openLongConversation(hint, hint === 'valid' ? 9 : 4)
      expect(pages).toEqual(hint === 'valid' ? [1, 9] : [1, 9, 2, 3, 4])
      expect(mocks.logsQueryFn).toHaveBeenCalledTimes(2)
      list.resolve(populatedLogsResponse)
      await screen.findByText('Previous conversation')
    },
  )

  it('seeks an authorized message even if the conversation list fails', async () => {
    mocks.logsQueryFn.mockRejectedValue(new ORPCError('FORBIDDEN'))
    const { pages } = await openLongConversation('valid')
    expect(pages).toEqual([1, 9])
  })

  it.each(['wrong conversation', 'stale position', 'unavailable'] as const)(
    'falls back to sequential log pages for an unusable hint (%s)',
    async (hint) => {
      const { pages } = await openLongConversation(hint)
      expect(pages).toEqual(hint === 'stale position' ? [1, 9, 2] : [1, 2])
    },
  )

  it('rejects a stale delegation when the handoff belongs to a different message', async () => {
    const conversation_id = '019a0000-0000-7000-8000-000000000101'
    const message_id = '019a0000-0000-7000-8000-000000000201'
    mocks.messagesQueryFn.mockResolvedValue({
      ...messagesResponse,
      data: [{ ...messagesResponse.data[0], conversation_id, message_id }],
    })
    mocks.nativeCalls.mockResolvedValue({
      target_execution: { agent_id: 'agent-1', conversation_id, message_id: 'another-turn' },
    })
    renderPage('agent-1', `?conversation_id=${conversation_id}&message_id=${message_id}`)
    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText('agentV2.agentDetail.logs.empty')).toBeVisible()
    expect(dialog.queryByText('Translated chapter summary')).not.toBeInTheDocument()
  })

  it.each([
    [403, 'agentV2.subagentCalls.permissionDenied'],
    [404, 'agentV2.agentDetail.logs.empty'],
    [410, 'agentV2.agentDetail.logs.empty'],
    [200, 'agentV2.agentDetail.logs.empty'],
  ] as const)(
    'does not substitute another turn for an inaccessible or missing message (%s)',
    async (status, label) => {
      if (status !== 200)
        mocks.messagesQueryFn.mockRejectedValue(new ORPCError('UNAVAILABLE', { status }))
      renderPage(
        'agent-1',
        '?conversation_id=019a0000-0000-7000-8000-000000000101&message_id=019a0000-0000-7000-8000-000000000201',
      )
      const dialog = await screen.findByRole('dialog')
      expect(await within(dialog).findByText(label)).toBeVisible()
      expect(within(dialog).queryByText('Translated chapter summary')).not.toBeInTheDocument()
    },
  )

  it('does not request details for an incomplete location', async () => {
    renderPage('agent-1', '?conversation_id=broken')
    expect(
      within(await screen.findByRole('dialog')).getByText('agentV2.agentDetail.logs.empty'),
    ).toBeVisible()
    expect(mocks.messagesQueryFn).not.toHaveBeenCalled()
  })

  afterEach(() => vi.useRealTimers())

  describe('Query contract', () => {
    it('should request logs with generated contract filters by default', async () => {
      renderPage()

      await waitFor(() => {
        expect(mocks.logsQueryFn).toHaveBeenCalled()
      })

      expect(getLatestLogsQueryInput()).toEqual({
        params: {
          agent_id: 'agent-1',
        },
        query: expect.objectContaining({
          keyword: undefined,
          limit: 10,
          page: 1,
          sort_by: 'created_at',
          sort_order: 'desc',
        }),
      })
      expect(getLatestLogsQueryInput().query).not.toHaveProperty('source')
      expect(getLatestLogsQueryInput().query).not.toHaveProperty('sources')
    })

    it('should send multiple source ids through the sources array filter', async () => {
      const user = userEvent.setup()

      renderPage()

      await user.click(
        await screen.findByRole('combobox', {
          name: 'agentV2.agentDetail.logs.filters.source.label',
        }),
      )
      await user.click(await screen.findByRole('option', { name: /Book Translation/ }))
      await user.click(await screen.findByRole('option', { name: /SVG Logo Design/ }))

      await waitFor(() => {
        expect(getLatestLogsQueryInput().query).toEqual(
          expect.objectContaining({
            sources: [
              'webapp:webapp-app-id',
              'workflow:workflow-app-id:workflow-id:v3:agent-node-id',
            ],
          }),
        )
      })

      expect(getLatestLogsQueryInput().query).not.toHaveProperty('source')
    })

    it('should translate Sort selection into sort_by and sort_order query params', async () => {
      const user = userEvent.setup()

      renderPage()

      const createdHeader = screen.getByRole('columnheader', {
        name: 'appLog.table.header.time',
      })
      const updatedHeader = screen.getByRole('columnheader', {
        name: 'appLog.table.header.updatedTime',
      })
      expect(createdHeader).toHaveAttribute('aria-sort', 'descending')
      expect(updatedHeader).not.toHaveAttribute('aria-sort')

      await user.click(screen.getByRole('button', { name: /common\.sorting\.sortBy/ }))
      await user.click(
        await screen.findByRole('menuitemradio', {
          name: 'appLog.table.header.updatedTime',
        }),
      )

      await waitFor(() => {
        expect(getLatestLogsQueryInput().query).toEqual(
          expect.objectContaining({
            sort_by: 'updated_at',
            sort_order: 'desc',
          }),
        )
      })

      expect(createdHeader).not.toHaveAttribute('aria-sort')
      expect(updatedHeader).toHaveAttribute('aria-sort', 'descending')

      await user.click(screen.getByRole('button', { name: 'common.sorting.ascending' }))

      await waitFor(() => {
        expect(getLatestLogsQueryInput().query).toEqual(
          expect.objectContaining({
            sort_by: 'updated_at',
            sort_order: 'asc',
          }),
        )
      })
      expect(createdHeader).not.toHaveAttribute('aria-sort')
      expect(updatedHeader).toHaveAttribute('aria-sort', 'ascending')
    })

    async function openUnreadConversation() {
      const user = userEvent.setup()
      mocks.logsQueryFn
        .mockResolvedValueOnce({
          ...populatedLogsResponse,
          data: [{ ...populatedLogsResponse.data[0]!, unread: true }],
        })
        .mockResolvedValue(populatedLogsResponse)
      renderPage()
      const row = within(await screen.findByRole('row', { name: /Previous conversation/ }))
      await user.click(row.getByRole('button', { name: 'Previous conversation' }))
      const drawer = within(screen.getByRole('dialog', { name: 'Previous conversation' }))
      return { row, drawer, user }
    }

    it.each(['list', 'messages'])(
      'reconciles the unread marker for a bookmarked conversation when %s arrive first',
      async (first) => {
        const agentId = '019a0000-0000-7000-8000-000000000100'
        const conversation_id = '019a0000-0000-7000-8000-000000000101'
        const message_id = '019a0000-0000-7000-8000-000000000102'
        const log = { ...populatedLogsResponse.data[0]!, conversation_id }
        const list = createDeferred<AgentLogListResponse>()
        const messages = createDeferred<AgentLogMessageListResponse>()
        mocks.logsQueryFn
          .mockReturnValueOnce(list.promise)
          .mockResolvedValue({ ...populatedLogsResponse, data: [log] })
        mocks.messagesQueryFn.mockReturnValue(messages.promise)
        renderPage(
          agentId,
          `?conversation_id=${conversation_id}&message_id=${message_id}&surface=agent_app`,
        )
        const drawer = within(await screen.findByRole('dialog'))
        const receiveList = () =>
          list.resolve({ ...populatedLogsResponse, data: [{ ...log, unread: true }] })
        const table = within(screen.getByRole('table', { hidden: true }))
        const unread = () => table.queryAllByText('appLog.table.unread')
        if (first === 'list') {
          receiveList()
          await table.findByText('Previous conversation')
        }
        expect(unread()).toHaveLength(first === 'list' ? 2 : 1)
        messages.resolve({
          ...messagesResponse,
          data: [{ ...messagesResponse.data[0]!, id: message_id, conversation_id, message_id }],
        })
        expect(await drawer.findByText('Translated chapter summary')).toBeVisible()
        if (first === 'messages') receiveList()
        await table.findByText('Previous conversation')
        // The column heading remains, but the unread marker disappears.
        await waitFor(() => expect(unread()).toHaveLength(1))
        expect(mocks.logsQueryFn).toHaveBeenCalledTimes(2)
      },
    )

    it('clears the unread marker once messages load while the drawer is open', async () => {
      const messages = createDeferred<AgentLogMessageListResponse>()
      mocks.messagesQueryFn.mockReturnValue(messages.promise)
      const { row, drawer, user } = await openUnreadConversation()
      const unread = 'appLog.table.unread'
      expect(row.getByText(unread)).toBeInTheDocument()
      messages.resolve(messagesResponse)
      expect(await drawer.findByText('Translated chapter summary')).toBeVisible()
      await waitFor(() => expect(row.queryByText(unread)).not.toBeInTheDocument())
      expect(mocks.logsQueryFn).toHaveBeenCalledTimes(2)
      await user.keyboard('{Escape}')
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(mocks.logsQueryFn).toHaveBeenCalledTimes(2)
    })

    it.each(['empty', 'loadFailed'])(
      'keeps the unread marker when the drawer shows %s',
      async (state) => {
        if (state === 'empty')
          mocks.messagesQueryFn.mockResolvedValue({ ...messagesResponse, data: [], total: 0 })
        else mocks.messagesQueryFn.mockRejectedValue(new Error('Failed to load messages'))
        const { row, drawer } = await openUnreadConversation()
        expect(await drawer.findByText(`agentV2.agentDetail.logs.${state}`)).toBeVisible()
        expect(row.getByText('appLog.table.unread')).toBeInTheDocument()
        expect(mocks.logsQueryFn).toHaveBeenCalledTimes(1)
      },
    )

    it('should expose unread status in the matching log row', async () => {
      const readLog = populatedLogsResponse.data[0]!
      mocks.logsQueryFn.mockResolvedValue({
        ...populatedLogsResponse,
        data: [
          readLog,
          { ...readLog, id: 'unread-log', title: 'Unread conversation', unread: true },
        ],
        total: 2,
      })

      renderPage()

      const unreadRow = await screen.findByRole('row', { name: /Unread conversation/ })
      const readRow = screen.getByRole('row', { name: /Previous conversation/ })
      expect(
        within(unreadRow).getByRole('cell', {
          name: 'appLog.table.unread',
        }),
      ).toBeInTheDocument()
      expect(within(readRow).queryByText('appLog.table.unread')).not.toBeInTheDocument()
    })

    it('includes the visible fallback label in an untitled log button name', async () => {
      mocks.logsQueryFn.mockResolvedValue({
        ...populatedLogsResponse,
        data: [{ ...populatedLogsResponse.data[0]!, title: '' }],
      })

      renderPage()

      expect(
        await screen.findByRole('button', {
          name: 'N/A conversation-1',
        }),
      ).toBeInTheDocument()
    })

    it('shows loading rows instead of a previous empty result while refetching', async () => {
      const user = userEvent.setup()
      const nextLogs = createDeferred<AgentLogListResponse>()
      mocks.logsQueryFn
        .mockResolvedValueOnce(emptyLogsResponse)
        .mockReturnValueOnce(nextLogs.promise)

      renderPage()

      const empty = await screen.findByText('appLog.table.empty.element.title')
      await user.click(screen.getByRole('button', { name: 'common.sorting.ascending' }))

      expect(await screen.findByRole('rowgroup', { busy: true })).toBeInTheDocument()
      expect(empty).not.toBeInTheDocument()

      nextLogs.resolve(populatedLogsResponse)
      expect(await screen.findByText('Previous conversation')).toBeInTheDocument()
      expect(screen.queryByRole('rowgroup', { busy: true })).not.toBeInTheDocument()
    })

    it('should keep existing log rows visible while filter changes refetch', async () => {
      const user = userEvent.setup()
      let resolveNextLogs: (value: AgentLogListResponse) => void = () => undefined
      const nextLogsPromise = new Promise<AgentLogListResponse>((resolve) => {
        resolveNextLogs = resolve
      })
      mocks.logsQueryFn
        .mockResolvedValueOnce(populatedLogsResponse)
        .mockReturnValueOnce(nextLogsPromise)

      renderPage()

      expect(await screen.findByText('Previous conversation')).toBeInTheDocument()

      await user.click(
        await screen.findByRole('combobox', {
          name: 'agentV2.agentDetail.logs.filters.source.label',
        }),
      )
      await user.click(await screen.findByRole('option', { name: /Book Translation/ }))

      await waitFor(() => {
        expect(getLatestLogsQueryInput().query).toEqual(
          expect.objectContaining({
            sources: ['webapp:webapp-app-id'],
          }),
        )
        expect(mocks.logsQueryFn).toHaveBeenCalledTimes(2)
      })

      expect(screen.getByText('Previous conversation')).toBeInTheDocument()
      expect(screen.getByRole('rowgroup', { busy: true })).toBeInTheDocument()

      resolveNextLogs(emptyLogsResponse)

      await waitFor(() => {
        expect(screen.queryByText('Previous conversation')).not.toBeInTheDocument()
      })
    })

    it('should drop the previous agent log rows while another agent loads', async () => {
      const otherAgentLogs = createDeferred<AgentLogListResponse>()
      mocks.logsQueryFn.mockImplementation(({ params }) =>
        params.agent_id === 'agent-1' ? populatedLogsResponse : otherAgentLogs.promise,
      )

      const { switchAgent } = renderPage()

      expect(await screen.findByText('Previous conversation')).toBeInTheDocument()

      switchAgent('agent-2')

      await waitFor(() => {
        expect(getLatestLogsQueryInput().params).toEqual({ agent_id: 'agent-2' })
      })
      expect(screen.queryByText('Previous conversation')).not.toBeInTheDocument()

      otherAgentLogs.resolve({
        ...populatedLogsResponse,
        data: [{ ...populatedLogsResponse.data[0]!, title: 'Other agent conversation' }],
      })

      expect(await screen.findByText('Other agent conversation')).toBeInTheDocument()
    })

    it('opens details from a row cell and restores focus to the log title on close', async () => {
      const user = userEvent.setup()
      mocks.logsQueryFn.mockResolvedValue(populatedLogsResponse)

      renderPage()

      const title = await screen.findByRole('button', { name: 'Previous conversation' })
      await user.click(screen.getByRole('cell', { name: 'end-user-1' }))

      expect(screen.getByRole('dialog', { name: 'Previous conversation' })).toBeInTheDocument()

      await waitFor(() => {
        expect(mocks.messagesQueryFn).toHaveBeenCalledWith({
          params: {
            agent_id: 'agent-1',
            conversation_id: 'conversation-1',
          },
          query: {
            limit: 100,
            page: 1,
            sort_by: 'created_at',
            sort_order: 'asc',
            sources: ['webapp:webapp-app-id'],
          },
        })
      })
      expect(screen.getByText('appLog.detail.conversationId')).toBeInTheDocument()
      expect(await screen.findByText('Translated chapter summary')).toBeInTheDocument()
      await user.keyboard('{Escape}')
      await waitFor(() => expect(title).toHaveFocus())
      expect(mocks.logsQueryFn).toHaveBeenCalledTimes(1)
    })

    it('does not refresh an unread WebApp conversation for a Workflow execution with the same ID', async () => {
      const workflow = workflowLogsResponse.data[0]!
      const conversation = {
        ...populatedLogsResponse.data[0]!,
        conversation_id: workflow.conversation_id,
        unread: true,
      }
      mocks.logsQueryFn.mockResolvedValue({
        ...workflowLogsResponse,
        data: [workflow, conversation],
        total: 2,
      })
      const user = userEvent.setup()
      renderPage()

      await user.click(await screen.findByRole('button', { name: 'Workflow agent execution' }))
      expect(await screen.findByText('Translated chapter summary')).toBeVisible()
      await user.keyboard('{Escape}')
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      expect(mocks.logsQueryFn).toHaveBeenCalledTimes(1)
      expect(
        within(screen.getByRole('row', { name: /Previous conversation/ })).getByText(
          'appLog.table.unread',
        ),
      ).toBeInTheDocument()
    })

    it('should identify workflow log details by execution id', async () => {
      const user = userEvent.setup()
      mocks.logsQueryFn.mockResolvedValue(workflowLogsResponse)

      renderPage()

      await user.click(await screen.findByRole('button', { name: 'Workflow agent execution' }))

      await waitFor(() => {
        expect(mocks.messagesQueryFn).toHaveBeenCalledWith({
          params: {
            agent_id: 'agent-1',
            conversation_id: 'execution-1',
          },
          query: {
            limit: 100,
            page: 1,
            sort_by: 'created_at',
            sort_order: 'asc',
            sources: ['workflow:workflow-app-id:workflow-id:v3:agent-node-id'],
          },
        })
      })
      expect(screen.getByText('agentV2.agentDetail.logs.executionId')).toBeInTheDocument()
      expect(screen.queryByText('appLog.detail.conversationId')).not.toBeInTheDocument()
    })
  })
})
