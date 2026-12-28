import type {
  AgentLogConversationItemResponse,
  AgentLogMessageItemResponse,
  AgentLogMessageListResponse,
  AgentThought,
  CallLogSummary,
  ConsoleCallLogsResponse,
  GetAgentByAgentIdLogsByConversationIdMessagesByMessageIdAgentCallsData,
} from '@dify/contracts/api/console/agent/types.gen'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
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
import { createAgentFixture } from '@/test/fixtures/agent'
import { render } from '@/test/render-with-router'
import { AgentLogDetailPanel } from '../components/log-detail-panel'

export const CONVERSATION_ID = '019a0000-0000-7000-8000-000000000101'
export const MESSAGE_ID_1 = '019a0000-0000-7000-8000-000000000201'
export const MESSAGE_ID_2 = '019a0000-0000-7000-8000-000000000202'
export const MESSAGE_ID_3 = '019a0000-0000-7000-8000-000000000203'

export const webappLog: AgentLogConversationItemResponse = {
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

export const firstCall: CallLogSummary = {
  call_id: '019a0000-0000-7000-8000-000000000301',
  target_id: TEST_APP_ID,
  target_kind: 'dify',
  created_at: '2026-12-14T02:00:00Z',
  reply_state: 'received',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded' },
}

export function createThought(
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

export function createLogMessage(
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

export function createMessageList(
  data: AgentLogMessageItemResponse[],
): AgentLogMessageListResponse {
  return {
    data,
    has_more: false,
    limit: 100,
    page: 1,
    total: data.length,
  }
}

export async function createTestI18n() {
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
export async function renderDetailPanel(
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

export async function expectConversationHeader(title: string) {
  const dialog = page.getByRole('dialog', { name: title })
  await expect.element(dialog.getByText('Conversation ID')).toBeVisible()
  await expect.element(dialog.getByText(CONVERSATION_ID)).toBeVisible()
  await expect
    .element(dialog.getByRole('button', { name: 'Copy', exact: true }).first())
    .toBeVisible()
  // The title names the sheet for assistive technology without a second, visible copy.
  expect(dialog.getByText(title, { exact: true }).elements()).toHaveLength(1)
}
