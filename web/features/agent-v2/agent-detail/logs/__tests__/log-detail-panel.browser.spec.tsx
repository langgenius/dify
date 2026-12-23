import type {
  AgentLogConversationItemResponse,
  AgentLogListResponse,
  AgentLogMessageItemResponse,
  AgentLogMessageListResponse,
  AgentLogSourceListResponse,
  AgentThought,
  AgentToolActivity,
  CallLogSummary,
  ConsoleCallLogsResponse,
  GetAgentByAgentIdLogsByConversationIdMessagesByMessageIdAgentCallsData,
} from '@dify/contracts/api/console/agent/types.gen'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import agentRoster from '@/i18n/locales/en-US/agent-roster.json'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import appAnnotation from '@/i18n/locales/en-US/app-annotation.json'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import tools from '@/i18n/locales/en-US/tools.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, installFakeApi, route } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { AgentLogDetailPanel } from '../components/log-detail-panel'
import { AgentLogsPage } from '../page'

vi.unmock('react-i18next')

const CONVERSATION_ID = '019a0000-0000-7000-8000-000000000101'
const MESSAGE_ID_1 = '019a0000-0000-7000-8000-000000000201'
const MESSAGE_ID_2 = '019a0000-0000-7000-8000-000000000202'
const MESSAGE_ID_3 = '019a0000-0000-7000-8000-000000000203'

const webappLog: AgentLogConversationItemResponse = {
  conversation_id: CONVERSATION_ID,
  id: CONVERSATION_ID,
  is_sub_agent: false,
  message_count: 1,
  source: {
    app_id: TEST_APP_ID,
    app_name: 'Agent WebApp',
    id: `webapp:${TEST_APP_ID}`,
    type: 'webapp',
  },
  status: 'success',
  title: 'Thinking log conversation',
  unread: false,
}

function createThought(
  overrides: Partial<AgentThought> & Pick<AgentThought, 'id' | 'position'>,
): AgentThought {
  return {
    message_id: MESSAGE_ID_1,
    thought: '',
    tool: '',
    tool_input: '',
    observation: '',
    tool_labels: {},
    files: [],
    ...overrides,
  }
}

function createLogMessage(
  overrides: Partial<AgentLogMessageItemResponse> & Pick<AgentLogMessageItemResponse, 'id'>,
): AgentLogMessageItemResponse {
  return {
    message_id: overrides.id,
    conversation_id: CONVERSATION_ID,
    query: 'Question',
    answer: 'Answer',
    status: 'success',
    answer_tokens: 5,
    message_tokens: 5,
    total_tokens: 10,
    total_price: '0',
    currency: 'USD',
    latency: 1,
    feedback_enabled: false,
    feedbacks: [],
    agent_thoughts: [],
    ...overrides,
  }
}

function createMessageList(data: AgentLogMessageItemResponse[]): AgentLogMessageListResponse {
  return {
    data,
    has_more: false,
    limit: 100,
    page: 1,
    total: data.length,
  }
}

async function createTestI18n() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    fallbackLng: 'en-US',
    keySeparator: false,
    interpolation: { escapeValue: false },
    resources: {
      'en-US': { agentRoster, agentV2, appAnnotation, appLog, common, tools, workflow },
    },
  })
  return i18n
}

type MessageCalls = GetAgentByAgentIdLogsByConversationIdMessagesByMessageIdAgentCallsData
async function renderDetailPanel(
  messages: AgentLogMessageListResponse,
  getCalls: (request: {
    params: MessageCalls['path']
    query?: MessageCalls['query']
  }) => ConsoleCallLogsResponse = () => ({ page: { items: [] } }),
  log = webappLog,
) {
  await page.viewport(1000, 800)
  onTestFinished(
    installFakeApi({
      console: {
        agent: {
          byAgentId: {
            get: () => createAgentFixture({ id: TEST_APP_ID, name: 'Delivery analyst' }),
            logs: {
              byConversationId: {
                messages: {
                  get: () => messages,
                  byMessageId: { agentCalls: { get: getCalls } },
                },
              },
            },
            traceRuns: {
              byMessageId: {
                get: ({ params }) => ({
                  source_id: params.message_id,
                  source_kind: 'message',
                  status: 'not_collected',
                }),
              },
            },
          },
        },
      },
    }),
  )
  const i18n = await createTestI18n()
  const { queryClient } = createConsoleQueryWrapper()
  onTestFinished(() => {
    queryClient.clear()
  })

  return render(
    <QueryClientTestProvider queryClient={queryClient}>
      <I18nextProvider i18n={i18n}>
        <Sheet open>
          <SheetContent className="w-150">
            <AgentLogDetailPanel agentId={TEST_AGENT_ID} log={log} />
          </SheetContent>
        </Sheet>
      </I18nextProvider>
    </QueryClientTestProvider>,
  )
}

async function expectConversationHeader(title: string) {
  const dialog = page.getByRole('dialog', { name: title })
  await expect.element(dialog.getByText('Conversation ID')).toBeVisible()
  await expect.element(dialog.getByText(CONVERSATION_ID)).toBeVisible()
  await expect
    .element(dialog.getByRole('button', { name: 'Copy', exact: true }).first())
    .toBeVisible()
  // The title names the sheet for assistive technology without a second, visible copy.
  expect(dialog.getByText(title, { exact: true }).elements()).toHaveLength(1)
}

it('shows interleaved thinking paragraphs and tool limit records in position order', async () => {
  const executedActivity: AgentToolActivity = {
    id: 'run-1:call-1',
    run_id: 'run-1',
    tool_call_id: 'call-1',
    tool_name: 'search',
    status: 'succeeded',
    call_limit: {
      tool_identity: 'provider:search',
      limit: 1,
      used: 1,
      execution_status: 'executed',
    },
  }
  const blockedActivity: AgentToolActivity = {
    id: 'run-1:call-2',
    run_id: 'run-1',
    tool_call_id: 'call-2',
    tool_name: 'search',
    status: 'not_executed',
    error: 'Call limit reached (1 per run). This request was not executed.',
    call_limit: {
      tool_identity: 'provider:search',
      limit: 1,
      used: 1,
      execution_status: 'not_executed',
      reason: 'call_limit_reached',
    },
  }
  const searchLabels = { search: { en_US: 'Search repositories', zh_Hans: '搜索仓库' } }

  const screen = await renderDetailPanel(
    createMessageList([
      createLogMessage({
        id: MESSAGE_ID_1,
        query: 'Find repository details twice',
        answer: 'Here is the final answer after hitting the tool limit.',
        latency: 1.25,
        // Intentionally unsorted to verify position-based ordering in the UI.
        agent_thoughts: [
          createThought({
            id: 'thought-4',
            position: 4,
            tool: 'search',
            tool_input: '{"query":"second"}',
            observation: 'Blocked by limit',
            tool_labels: searchLabels,
            tool_activity: blockedActivity,
          }),
          createThought({
            id: 'thought-2',
            position: 2,
            tool: 'search',
            tool_input: '{"query":"first"}',
            observation: '{"hits":2}',
            tool_labels: searchLabels,
            tool_activity: executedActivity,
          }),
          createThought({
            id: 'thought-1',
            position: 1,
            thought: '  First reasoning before searching  ',
          }),
          createThought({
            id: 'thought-3',
            position: 3,
            thought: 'Second reasoning before retrying search',
          }),
        ],
      }),
    ]),
  )

  await expect
    .element(screen.getByText('Here is the final answer after hitting the tool limit.'))
    .toBeVisible()
  const thinkingToggle = screen.getByRole('button', { name: 'Thinking · 1.25s' })
  await expect.element(thinkingToggle).toHaveAttribute('aria-expanded', 'false')
  await expect.element(screen.getByText('First reasoning before searching')).not.toBeInTheDocument()

  await thinkingToggle.click()
  await expect.element(thinkingToggle).toHaveAttribute('aria-expanded', 'true')

  const firstThought = screen.getByText('First reasoning before searching')
  const secondThought = screen.getByText('Second reasoning before retrying search')
  const toolButtons = screen.getByRole('button', { name: /Search repositories/ })
  const blockedButton = screen.getByRole('button', { name: /1 of 1 call used/ })

  await expect.element(firstThought).toBeVisible()
  await expect.element(secondThought).toBeVisible()
  await expect.element(toolButtons.nth(0)).toBeVisible()
  await expect.element(toolButtons.nth(1)).toBeVisible()
  await expect.element(blockedButton).toBeVisible()
  await expect.element(screen.getByText('Not executed')).toBeVisible()
  expect(toolButtons.elements()).toHaveLength(2)

  const [firstToolEl, blockedToolEl] = toolButtons.elements()
  expect(blockedToolEl).toBe(blockedButton.element())
  expect(firstToolEl).not.toBe(blockedButton.element())

  expect(
    firstThought.element().compareDocumentPosition(firstToolEl!) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(
    firstToolEl!.compareDocumentPosition(secondThought.element()) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(
    secondThought.element().compareDocumentPosition(blockedToolEl!) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()

  await blockedButton.click()
  await expect
    .element(screen.getByText('Call limit reached (1 per run). This request was not executed.'))
    .toBeVisible()
  await expect.element(screen.getByText('Blocked by limit')).not.toBeInTheDocument()
})

it('skips blank thoughts, keeps tool-only records, and omits empty thinking sections', async () => {
  const screen = await renderDetailPanel(
    createMessageList([
      createLogMessage({
        id: MESSAGE_ID_1,
        query: 'Run tool with blank thoughts',
        answer: 'Tool-only answer',
        latency: 0.8,
        agent_thoughts: [
          createThought({ id: 'blank-1', position: 1, thought: '  \n\t  ' }),
          createThought({
            id: 'tool-only-2',
            position: 2,
            thought: '   ',
            tool: 'lookup',
            tool_input: '{"id":"42"}',
            observation: '{"ok":true}',
            tool_labels: { lookup: { en_US: 'Lookup record', zh_Hans: '查询记录' } },
          }),
        ],
      }),
      createLogMessage({
        id: MESSAGE_ID_2,
        query: 'Only blank thoughts',
        answer: 'Blank-thought answer',
        latency: 0.5,
        agent_thoughts: [
          createThought({
            id: 'blank-only',
            message_id: MESSAGE_ID_2,
            position: 1,
            thought: ' \n ',
          }),
        ],
      }),
      createLogMessage({
        id: MESSAGE_ID_3,
        query: 'No thoughts at all',
        answer: 'No-activity answer',
        latency: 0.4,
        agent_thoughts: [],
      }),
    ]),
  )

  await expect.element(screen.getByText('Tool-only answer')).toBeVisible()
  await expect.element(screen.getByText('Blank-thought answer')).toBeVisible()
  await expect.element(screen.getByText('No-activity answer')).toBeVisible()

  const toolOnlyToggle = screen.getByRole('button', { name: 'Thinking · 0.8s' })
  await expect.element(toolOnlyToggle).toBeVisible()
  expect(screen.getByRole('button', { name: /^Thinking/ }).elements()).toHaveLength(1)

  await toolOnlyToggle.click()
  await expect.element(screen.getByRole('button', { name: /Lookup record/ })).toBeVisible()
})

it('shows saved thinking-only content when opening and reopening a historical conversation', async () => {
  await page.viewport(1280, 800)
  const sources: AgentLogSourceListResponse = {
    data: [webappLog.source!],
    groups: [{ type: 'webapp', label: 'WEBAPP', sources: [webappLog.source!] }],
  }
  const logs: AgentLogListResponse = {
    data: [webappLog],
    has_more: false,
    limit: 25,
    page: 1,
    total: 1,
  }
  const messages = createMessageList([
    createLogMessage({
      id: MESSAGE_ID_1,
      query: 'Explain the reasoning',
      answer: 'Final explanation',
      latency: 1.5,
      agent_thoughts: [
        createThought({
          id: 'thought-only-1',
          position: 1,
          thought: 'Saved reasoning visible even when chat Show thinking is off',
        }),
      ],
    }),
  ])

  onTestFinished(
    installFakeApi({
      console: {
        agent: {
          byAgentId: {
            logSources: { get: () => sources },
            logs: {
              get: () => logs,
              byConversationId: {
                messages: {
                  get: () => messages,
                  byMessageId: { agentCalls: { get: () => ({ page: { items: [] } }) } },
                },
              },
            },
            traceRuns: {
              byMessageId: {
                get: ({ params }) => ({
                  source_id: params.message_id,
                  source_kind: 'message',
                  status: 'not_collected',
                }),
              },
            },
          },
        },
      },
    }),
  )

  const i18n = await createTestI18n()
  const { queryClient } = createConsoleQueryWrapper()
  const { wrapper: UrlState } = createNuqsTestWrapper()
  onTestFinished(() => {
    queryClient.clear()
  })

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <UrlState>
        <I18nextProvider i18n={i18n}>
          <div style={{ width: 1200, height: 760 }}>
            <AgentLogsPage agentId={TEST_AGENT_ID} />
          </div>
        </I18nextProvider>
      </UrlState>
    </QueryClientTestProvider>,
  )

  await screen.getByText('Thinking log conversation').click()
  await expect.element(screen.getByText('Final explanation')).toBeVisible()
  await expectConversationHeader(webappLog.title!)
  await screen.getByRole('button', { name: 'Thinking · 1.5s' }).click()
  await expect
    .element(screen.getByText('Saved reasoning visible even when chat Show thinking is off'))
    .toBeVisible()

  await screen.getByRole('button', { name: 'Close' }).click()
  await expect.element(screen.getByText('Final explanation')).not.toBeInTheDocument()

  await screen.getByText('Thinking log conversation').click()
  const reopenedToggle = screen.getByRole('button', { name: 'Thinking · 1.5s' })
  await expect.element(reopenedToggle).toHaveAttribute('aria-expanded', 'false')
  await reopenedToggle.click()
  await expect
    .element(screen.getByText('Saved reasoning visible even when chat Show thinking is off'))
    .toBeVisible()
})

const firstCall: CallLogSummary = {
  call_id: '019a0000-0000-7000-8000-000000000301',
  target_id: TEST_APP_ID,
  target_kind: 'dify',
  created_at: '2026-12-14T02:00:00Z',
  reply_state: 'received',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded' },
}

// spec: agent-v2-conversation-runtime/display-a-localized-fallback-for-an-empty-task
it('titles a blank delegated panel with its authorized caller instead of its conversation ID', async () => {
  const screen = await renderDetailPanel(createMessageList([]), undefined, {
    ...webappLog,
    is_sub_agent: true,
    caller_agent_name: 'Order assistant',
    title: ' ',
  })
  await expect
    .element(screen.getByRole('dialog', { name: 'Called by Order assistant' }))
    .toBeVisible()
})

// spec: agent-v2-conversation-runtime/show-the-original-task-on-temporary-call-logs
it('shows original temporary task titles in recorded calls without expanding their details', async () => {
  const call = { ...firstCall, target_kind: 'temporary' as const, task_title: 'Check stock' }
  const screen = await renderDetailPanel(
    createMessageList([createLogMessage({ id: MESSAGE_ID_1 })]),
    () => ({
      page: {
        items: [
          call,
          { ...call, call_id: MESSAGE_ID_2, previous_call_id: call.call_id },
          { ...call, call_id: MESSAGE_ID_3, task_name: 'First batch', task_title: null },
          { ...call, call_id: CONVERSATION_ID, task_title: null },
        ],
      },
    }),
  )
  await screen.getByRole('button', { name: /^Thinking/ }).click()
  await expect
    .poll(() => screen.getByRole('button', { name: 'Check stock' }).elements().length)
    .toBe(2)
  await expect.element(screen.getByRole('button', { name: 'First batch' })).toBeVisible()
  await expect.element(screen.getByRole('button', { name: 'Temporary agent' })).toBeVisible()
})

it('explains an unstarted call with the readable target name in Agent logs', async () => {
  const call = {
    ...firstCall,
    status: 'not_executed',
    status_details: { lifecycle_status: 'not_executed', reason: 'deleted' },
  } as const
  const screen = await renderDetailPanel(
    createMessageList([createLogMessage({ id: MESSAGE_ID_1 })]),
    ({ query }) =>
      query?.call_id
        ? { detail: { ...call, input: { task: 'Check delivery' } } }
        : { page: { items: [call] } },
  )
  await screen.getByRole('button', { name: /Thinking/ }).click()
  await screen.getByRole('button', { name: /Delivery analyst.*Not executed/ }).click()
  const note = screen.getByRole('note')
  await expect.element(note).toHaveTextContent('Delivery analyst was deleted.')
  expect(note.element().getBoundingClientRect().top).toBeGreaterThan(
    screen.getByText('Check delivery').element().getBoundingClientRect().bottom,
  )
})

// spec: agent-v2-conversation-runtime/inspect-calls-across-turns
it('orders recorded calls with thoughts and tools, isolates turns and pages exchanges independently', async () => {
  const secondCall = {
    ...firstCall,
    call_id: '019a0000-0000-7000-8000-000000000302',
    previous_call_id: firstCall.call_id,
    created_at: '2026-12-14T02:00:04Z',
  }
  const start = Date.parse(firstCall.created_at) / 1000
  const screen = await renderDetailPanel(
    createMessageList([
      createLogMessage({
        id: MESSAGE_ID_1,
        answer: 'First result',
        agent_thoughts: [
          createThought({
            id: 'before',
            position: 1,
            thought: 'Checking delivery',
            created_at: start - 1,
          }),
          createThought({ id: 'after', position: 2, tool: 'inventory', created_at: start + 1 }),
        ],
      }),
      createLogMessage({ id: MESSAGE_ID_2, answer: 'Calls only', latency: 2 }),
      createLogMessage({ id: MESSAGE_ID_3, answer: 'Still readable', latency: 3 }),
    ]),
    ({ params, query }) => {
      if (params.message_id === MESSAGE_ID_3) throw apiError({ status: 403, message: 'Forbidden' })
      if (params.message_id === MESSAGE_ID_1) return { page: { items: [firstCall] } }
      if (query?.call_id === secondCall.call_id)
        return {
          detail: {
            ...secondCall,
            input: { task: 'Repeat check' },
            output: { text: 'Second result' },
            messages: [
              {
                sequence: query.after_sequence ? 2 : 1,
                created_at: secondCall.created_at,
                type: 'progress',
                role: 'subagent',
                payload: query.after_sequence ? 'Later update' : 'Early update',
              },
            ],
            has_more: !query.after_sequence,
            next_sequence: 1,
          },
        }
      if (query?.after_call_id === firstCall.call_id)
        return { page: { items: [firstCall, secondCall] } }
      return { page: { items: [firstCall], next_call_id: firstCall.call_id } }
    },
  )
  const first = screen.getByRole('button', { name: 'Thinking · 1s' })
  const second = screen.getByRole('button', { name: 'Thinking · 2s' })
  await expect.element(second).toHaveAttribute('aria-expanded', 'false')
  await expect.element(screen.getByText('Still readable')).toBeVisible()
  expect(screen.getByRole('button', { name: /^Thinking/ }).elements()).toHaveLength(2)
  await first.click()
  const analysts = screen.getByRole('button', { name: /Delivery analyst/ })
  await expect.element(analysts).toBeVisible()
  const before = screen.getByText('Checking delivery').element()
  const after = screen.getByText('inventory').element()
  expect(
    before.compareDocumentPosition(analysts.element()) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(
    analysts.element().compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  await first.click()
  await second.click()
  await screen.getByRole('button', { name: 'Load more', exact: true }).click()
  await expect.poll(() => analysts.elements().length).toBe(2)
  await analysts.nth(1).click()
  await expect.element(screen.getByText('Repeat check')).toBeVisible()
  await expect.element(screen.getByText('Early update')).toBeVisible()
  await screen.getByRole('button', { name: 'Load More', exact: true }).click()
  await expect.element(screen.getByText('Later update')).toBeVisible()
  await expect.element(screen.getByText('Early update')).toBeVisible()
  await expect.element(screen.getByText('Second result')).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .not.toBeInTheDocument()
})

it('renders the recorded task and reply as read-only Markdown', async () => {
  const screen = await renderDetailPanel(
    createMessageList([createLogMessage({ id: MESSAGE_ID_1 })]),
    ({ query }) =>
      query?.call_id
        ? {
            detail: {
              ...firstCall,
              input: { task: 'Check the **discount**.' },
              output: { text: '- Apply `0.5%` to the order.' },
            },
          }
        : { page: { items: [firstCall] } },
  )
  await screen.getByRole('button', { name: 'Thinking · 1s' }).click()
  await screen.getByRole('button', { name: /Delivery analyst/ }).click()
  await expect.element(screen.getByRole('strong')).toHaveTextContent('discount')
  await expect.element(screen.getByRole('listitem').getByRole('code')).toHaveTextContent('0.5%')
})

// spec: agent-v2-conversation-runtime/locate-an-authorized-target-message
it('opens a bookmarked conversation outside the list and scrolls to its delegated message on the next page', async () => {
  await page.viewport(1100, 720)
  const target = createLogMessage({ id: MESSAGE_ID_2, answer: 'Exact delegated answer' })
  const earlier = createLogMessage({
    id: MESSAGE_ID_1,
    answer: 'Earlier answer',
    query: 'Previous turn. '.repeat(600),
  })
  onTestFinished(
    installFakeApi({
      console: {
        agent: {
          byAgentId: {
            get: () => createAgentFixture({ id: TEST_APP_ID, name: 'Delivery analyst' }),
            logSources: { get: () => ({ data: [], groups: [] }) },
            logs: {
              get: () => ({ data: [], page: 1, limit: 25, total: 0, has_more: false }),
              byConversationId: {
                messages: {
                  get: ({ query, params }) => {
                    if (params.conversation_id !== CONVERSATION_ID)
                      throw apiError({ status: 404, message: 'Missing' })
                    return query?.page === 2
                      ? { ...createMessageList([target]), page: 2, total: 2 }
                      : { ...createMessageList([earlier]), has_more: true, total: 2 }
                  },
                },
              },
              agentCalls: {
                bySourceCallId: {
                  get: ({ params }) => ({
                    target_execution: {
                      agent_id: TEST_AGENT_ID,
                      conversation_id: CONVERSATION_ID,
                      message_id: params.source_call_id,
                      execution_id: TEST_APP_ID,
                      status: 'succeeded',
                    },
                    page: { items: params.source_call_id === MESSAGE_ID_2 ? [firstCall] : [] },
                  }),
                },
              },
            },
            traceRuns: {
              byMessageId: {
                get: ({ params }) => ({
                  source_id: params.message_id,
                  source_kind: 'message',
                  status: 'not_collected',
                }),
              },
            },
          },
        },
      },
    }),
  )
  const i18n = await createTestI18n()
  const { queryClient } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({
    searchParams: { conversation_id: CONVERSATION_ID, message_id: MESSAGE_ID_2 },
    hasMemory: true,
  })
  const bookmark = (visit: number) => (
    <QueryClientTestProvider queryClient={queryClient}>
      <UrlState key={visit}>
        <I18nextProvider i18n={i18n}>
          <AgentLogsPage agentId={TEST_AGENT_ID} />
        </I18nextProvider>
      </UrlState>
    </QueryClientTestProvider>
  )
  const screen = await render(bookmark(1))
  const answer = screen.getByText('Exact delegated answer')
  await expect.element(answer).toBeInViewport({ ratio: 1 })
  await screen.getByRole('button', { name: /Thinking/ }).click()
  await expect.element(screen.getByRole('button', { name: /Delivery analyst/ })).toBeVisible()
  await screen.rerender(bookmark(2))
  await expect.element(answer).toBeInViewport({ ratio: 1 })
  await expect
    .element(screen.getByRole('button', { name: /Thinking/ }))
    .toHaveAttribute('aria-expanded', 'false')
  await expect.element(screen.getByRole('dialog', { name: 'Subagent conversation' })).toBeVisible()
  await screen.getByRole('button', { name: 'Close' }).click()
  await expect.element(answer).not.toBeInTheDocument()
  await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].queryString).toBe('')
})

// spec: agent-v2-conversation-runtime/return-to-the-immediate-caller
it.each(['short', 'long'] as const)(
  'keeps the caller link fully clickable above a %s conversation',
  async (length) => {
    const long = length === 'long'
    await page.viewport(1100, long ? 720 : 505)
    const stock = 'There are 380 units in stock.'
    const earlier = createLogMessage({
      id: MESSAGE_ID_1,
      query: 'Check the remaining stock for PO-2048.',
      answer: long
        ? [
            stock,
            ...Array.from(
              { length: 90 },
              (_, i) => `Warehouse ${i + 1} • ${i < 20 ? 5 : 4} units available`,
            ),
          ].join('\n\n')
        : stock,
    })
    const target = createLogMessage({
      id: MESSAGE_ID_2,
      query: 'Confirm the shipping date for PO-2048.',
      answer: 'The earliest available shipment is in week 7.',
      created_at: 1797821100,
    })
    const parentSources: string[][] = []
    const parentCalls = `/agent/${TEST_APP_ID}/logs/${MESSAGE_ID_3}/messages/${MESSAGE_ID_1}/agent-calls`
    const delegation = { ...firstCall, target_id: TEST_AGENT_ID, call_id: MESSAGE_ID_2 }
    const detailRequests = vi.fn()
    const profileRequests = vi.fn()
    let mismatch = false
    const log = {
      ...webappLog,
      title: 'Shipping availability',
      is_sub_agent: true,
      caller_agent_name: 'Order assistant',
    }
    onTestFinished(
      installFakeApi({
        // The generated response on this branch strips the newer caller_location field.
        routes: [
          // Newer parent log detail fields are not yet in the generated fixture schema.
          route('GET', 'console', parentCalls, ({ url }) => {
            if (!url.searchParams.has('call_id')) return { page: { items: [delegation] } }
            detailRequests(url.searchParams.get('call_id'))
            return {
              detail: {
                ...delegation,
                target_id: mismatch ? TEST_APP_ID : TEST_AGENT_ID,
                target_name: mismatch ? 'Unrelated target' : 'Warehouse analyst',
                target_icon: { icon_type: 'emoji', icon: '📦', icon_background: '#FFEAD5' },
                input: { task: 'Check inventory and shipping for PO-2048.' },
                output: { text: '380 units available for shipment in week 7.' },
              },
            }
          }),
          route(
            'GET',
            'console',
            `/agent/${TEST_AGENT_ID}/logs/agent-calls/:messageId`,
            ({ params }) => ({
              caller_location: {
                surface: 'agent_app',
                agent_id: TEST_APP_ID,
                conversation_id: MESSAGE_ID_3,
                message_id: MESSAGE_ID_1,
                call_id: MESSAGE_ID_2,
              },
              target_execution: {
                agent_id: TEST_AGENT_ID,
                conversation_id: CONVERSATION_ID,
                message_id: params.messageId,
                execution_id: TEST_APP_ID,
                status: 'succeeded',
              },
              page: { items: [] },
            }),
          ),
        ],
        console: {
          agent: {
            byAgentId: {
              get: ({ params }) => {
                if (params.agent_id !== TEST_AGENT_ID)
                  return createAgentFixture({ id: TEST_APP_ID, name: 'Order assistant' })
                profileRequests(params.agent_id)
                throw apiError({ status: 403, message: 'Preview forbidden' })
              },
              logSources: { get: () => ({ data: [], groups: [] }) },
              logs: {
                get: ({ query, params }) => {
                  if (params.agent_id === TEST_APP_ID)
                    return { data: [], page: 1, limit: 25, total: 0, has_more: false }
                  // Long histories also exercise a direct visit with the target absent
                  // from the active filters and on the next page of the minute lookup.
                  const other = {
                    ...log,
                    id: MESSAGE_ID_3,
                    conversation_id: MESSAGE_ID_3,
                    caller_agent_name: 'Other assistant',
                  }
                  const lookup =
                    query?.start === '2026-12-21 02:45' &&
                    query.end === '2026-12-21 02:46' &&
                    query.sources?.[0] === 'webapp'
                  const current = query?.page ?? 1
                  return {
                    data: [!long || (lookup && current === 2) ? log : other],
                    page: current,
                    limit: 25,
                    total: long ? 2 : 1,
                    has_more: long && current === 1,
                  }
                },
                byConversationId: {
                  messages: {
                    get: ({ query, params }) => {
                      if (
                        params.agent_id === TEST_APP_ID &&
                        params.conversation_id === MESSAGE_ID_3
                      ) {
                        parentSources.push(query?.sources ?? [])
                        if (query?.sources?.[0] !== (long ? 'debugger' : 'webapp'))
                          return createMessageList([])
                        if (long && query.page === 1)
                          return {
                            ...createMessageList([
                              createLogMessage({ id: MESSAGE_ID_1, answer: 'Other conversation' }),
                            ]),
                            total: 2,
                            has_more: true,
                          }
                        return {
                          ...createMessageList([
                            createLogMessage({
                              id: MESSAGE_ID_1,
                              conversation_id: MESSAGE_ID_3,
                              query: 'When can you ship PO-2048?',
                              answer: 'We can ship all 380 units in week 7.',
                            }),
                          ]),
                          page: query.page,
                          total: long ? 2 : 1,
                        }
                      }
                      return query?.page === 2
                        ? { ...createMessageList([target]), page: 2, total: 2 }
                        : { ...createMessageList([earlier]), total: 2, has_more: true }
                    },
                  },
                },
              },
              traceRuns: {
                byMessageId: {
                  get: ({ params }) => ({
                    source_id: params.message_id,
                    source_kind: 'message',
                    status: 'not_collected',
                  }),
                },
              },
            },
          },
        },
      }),
    )
    const i18n = await createTestI18n()
    const { wrapper: Providers } = createConsoleQueryWrapper({
      accountProfile: { timezone: 'UTC' },
    })
    const logsPage = (agentId: string, searchParams: string) => {
      const { wrapper: UrlState } = createNuqsTestWrapper({ searchParams })
      return (
        <Providers>
          <UrlState>
            <I18nextProvider i18n={i18n}>
              <AgentLogsPage agentId={agentId} />
            </I18nextProvider>
          </UrlState>
        </Providers>
      )
    }
    const screen = await render(
      logsPage(TEST_AGENT_ID, `?conversation_id=${CONVERSATION_ID}&message_id=${MESSAGE_ID_2}`),
    )
    const caller = screen.getByRole('link', { name: 'Called by Order assistant' })
    const answer = screen.getByText(target.answer)
    await expect.element(answer).toBeInViewport({ ratio: 1 })
    await expect.element(caller).toBeVisible()
    await expectConversationHeader(log.title)
    const link = caller.element()
    const bounds = link.getBoundingClientRect()
    const row = link.parentElement!.getBoundingClientRect()
    expect(bounds.height).toBeGreaterThan(0)
    expect(bounds.top).toBeGreaterThanOrEqual(row.top)
    expect(bounds.bottom).toBeLessThanOrEqual(row.bottom)
    await expect.element(caller).toBeInViewport({ ratio: 1 })
    const before = answer.element().getBoundingClientRect().top
    await userEvent.wheel(answer, { delta: { y: -240 } })
    await expect.poll(() => answer.element().getBoundingClientRect().top > before).toBe(long)
    expect(link.getBoundingClientRect().top).toBe(bounds.top)
    const activate = vi.fn((event: Event) => event.preventDefault())
    link.addEventListener('click', activate, { once: true })
    await caller.click()
    expect(activate).toHaveBeenCalledOnce()
    await expect
      .element(caller)
      .toHaveAttribute(
        'href',
        `/agents/${TEST_APP_ID}/logs?conversation_id=${MESSAGE_ID_3}&message_id=${MESSAGE_ID_1}&surface=agent_app`,
      )
    // Follow the actual link in the test router without navigating away from Vitest.
    const destination = new URL(link.getAttribute('href')!, window.location.href)
    await screen.rerender(logsPage(TEST_APP_ID, destination.search))
    await expect
      .element(screen.getByText('We can ship all 380 units in week 7.'))
      .toBeInViewport({ ratio: 1 })
    expect(parentSources).toEqual(long ? [['webapp'], ['debugger'], ['debugger']] : [['webapp']])
    await expect.element(screen.getByText('Other conversation')).not.toBeInTheDocument()
    await screen.getByRole('button', { name: /Thinking/ }).click()
    const unknown = screen.getByRole('button', { name: /^Agent\b/ })
    await expect.element(unknown).toBeVisible()
    expect(detailRequests).not.toHaveBeenCalled()
    await unknown.click()
    const named = screen.getByRole('button', { name: /Warehouse analyst/ })
    await expect.element(named).toHaveAttribute('aria-expanded', 'true')
    expect(named.element().textContent).toContain('📦')
    await expect
      .element(screen.getByText('380 units available for shipment in week 7.'))
      .toBeVisible()
    await expect
      .element(screen.getByRole('link', { name: 'Open agent logs' }))
      .not.toBeInTheDocument()
    expect(detailRequests).toHaveBeenCalledExactlyOnceWith(MESSAGE_ID_2)
    expect(profileRequests).toHaveBeenCalledExactlyOnceWith(TEST_AGENT_ID)
    await named.click()
    await expect
      .element(screen.getByText('380 units available for shipment in week 7.'))
      .not.toBeInTheDocument()
    mismatch = true
    await named.click()
    await expect.element(screen.getByRole('button', { name: 'Retry' })).toBeVisible()
    await expect.element(unknown).toBeVisible()
    await expect.element(named).not.toBeInTheDocument()
    await expect.element(screen.getByText('Unrelated target')).not.toBeInTheDocument()
  },
)
