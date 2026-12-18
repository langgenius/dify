import type {
  AgentLogConversationItemResponse,
  AgentLogListResponse,
  AgentLogMessageItemResponse,
  AgentLogMessageListResponse,
  AgentLogSourceListResponse,
  AgentThought,
  AgentToolActivity,
} from '@dify/contracts/api/console/agent/types.gen'
import {
  Drawer,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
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
import { installFakeApi } from '@/test/fake-api'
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

async function renderDetailPanel(messages: AgentLogMessageListResponse) {
  await page.viewport(1000, 800)
  onTestFinished(
    installFakeApi({
      console: {
        agent: {
          byAgentId: {
            logs: {
              byConversationId: {
                messages: {
                  get: () => messages,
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
        <Drawer open>
          <DrawerPortal>
            <DrawerViewport>
              <DrawerPopup className="h-200 w-150">
                <DrawerContent>
                  <AgentLogDetailPanel agentId={TEST_AGENT_ID} log={webappLog} onClose={() => {}} />
                </DrawerContent>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>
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
                messages: { get: () => messages },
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
