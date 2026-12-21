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
import { page } from 'vite-plus/test/browser'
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
import { apiError, installFakeApi } from '@/test/fake-api'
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
            <AgentLogDetailPanel agentId={TEST_AGENT_ID} log={webappLog} />
          </SheetContent>
        </Sheet>
      </I18nextProvider>
    </QueryClientTestProvider>,
  )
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
  await expect.element(answer).toBeVisible()
  await expect
    .poll(() => answer.element().getBoundingClientRect().bottom)
    .toBeLessThan(window.innerHeight)
  await screen.getByRole('button', { name: /Thinking/ }).click()
  await expect.element(screen.getByRole('button', { name: /Delivery analyst/ })).toBeVisible()
  await screen.rerender(bookmark(2))
  await expect.element(answer).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: /Thinking/ }))
    .toHaveAttribute('aria-expanded', 'false')
  await screen.getByRole('button', { name: 'Close' }).click()
  await expect.element(answer).not.toBeInTheDocument()
  await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].queryString).toBe('')
})
