import type {
  AgentLogConversationItemResponse,
  AgentLogMessageListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { AgentLogDetailPanel } from '../components/log-detail-panel'

const mocks = vi.hoisted(() => ({
  feedbackMutationFn: vi.fn(),
  messagesQueryFn: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}))

vi.mock('@/app/notifications', () => ({
  toast: {
    error: mocks.toastError,
    success: mocks.toastSuccess,
  },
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
      'agent.byAgentId.feedbacks.post': mocks.feedbackMutationFn,
      'agent.byAgentId.traceRuns.byMessageId.get': async () => ({ status: 'not_collected' }),
      'apps.byAppId.traceRuns.bySourceKind.bySourceId.get': async () => ({
        status: 'not_collected',
      }),
      'agent.byAgentId.logs.byConversationId.messages.get': mocks.messagesQueryFn,
    }),
  }
})

const webappLog: AgentLogConversationItemResponse = {
  conversation_id: 'conversation-1',
  id: 'conversation-1',
  is_sub_agent: false,
  message_count: 1,
  source: {
    app_id: 'app-1',
    app_name: 'Agent WebApp',
    id: 'webapp:app-1',
    type: 'webapp',
  },
  status: 'success',
  title: 'Feedback conversation',
  unread: false,
}

const workflowLog: AgentLogConversationItemResponse = {
  ...webappLog,
  conversation_id: 'execution-1',
  id: 'execution-1',
  source: {
    app_id: 'workflow-app-1',
    app_name: 'Workflow App',
    id: 'workflow:workflow-app-1:workflow-1:v1:node-1',
    node_id: 'node-1',
    type: 'workflow',
    workflow_id: 'workflow-1',
    workflow_version: 'v1',
  },
}

const webappMessages: AgentLogMessageListResponse = {
  data: [
    {
      answer: 'Answer',
      answer_tokens: 4,
      conversation_id: 'conversation-1',
      currency: 'USD',
      feedback_enabled: true,
      feedbacks: [
        { content: 'Helpful', from_source: 'user', rating: 'like' },
        { content: 'Needs work', from_source: 'admin', rating: 'dislike' },
      ],
      id: 'message-1',
      latency: 1.25,
      message_id: 'message-1',
      message_tokens: 3,
      query: 'Question',
      status: 'success',
      total_price: '0.001',
      total_tokens: 7,
    },
  ],
  has_more: false,
  limit: 100,
  page: 1,
  total: 1,
}

const thoughtMessages: AgentLogMessageListResponse = {
  ...webappMessages,
  data: [
    {
      ...webappMessages.data[0]!,
      agent_thoughts: [
        {
          id: 'tool-1',
          message_id: 'message-1',
          position: 2,
          thought: 'Inspect the workspace',
          answer: 'Progress update',
          tool: 'shell_run',
          tool_input: 'ls /workspace',
          observation: 'report.txt',
          tool_labels: { shell_run: { en_US: 'List workspace', zh_Hans: '列出工作区' } },
          files: ['tool-file'],
        },
        {
          id: 'thought-1',
          message_id: 'message-1',
          position: 1,
          thought: 'Plan the response',
          tool_labels: null,
          files: [],
        },
      ],
      message_files: [
        {
          id: 'input-file',
          filename: 'brief.txt',
          belongs_to: 'user',
          type: 'document',
          transfer_method: 'local_file',
          url: '/files/brief',
          mime_type: 'text/plain',
        },
        {
          id: 'tool-file',
          filename: 'report.txt',
          belongs_to: 'assistant',
          type: 'document',
          transfer_method: 'tool_file',
          url: '/files/report',
          mime_type: 'text/plain',
        },
      ],
    },
  ],
}

function renderPanel(
  log: AgentLogConversationItemResponse,
  messages: AgentLogMessageListResponse,
  refreshedMessages = messages,
) {
  mocks.messagesQueryFn.mockResolvedValueOnce(messages).mockResolvedValue(refreshedMessages)
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })

  render(
    <QueryClientTestProvider queryClient={queryClient}>
      <Sheet open>
        <SheetContent>
          <AgentLogDetailPanel agentId="agent-1" log={log} />
        </SheetContent>
      </Sheet>
    </QueryClientTestProvider>,
  )
}

describe('AgentLogDetailPanel', () => {
  // Markdown reaches the DOM through next/dynamic; warm the chunk so lazy
  // resolution does not race the thought assertions.
  beforeAll(async () => {
    await import('@/app/components/base/markdown/streamdown-wrapper')
  })

  beforeEach(() => {
    vi.resetAllMocks()
    mocks.feedbackMutationFn.mockResolvedValue({ result: 'success' })
  })

  it('maps user and admin feedback and removes operator feedback for webapp messages', async () => {
    const user = userEvent.setup()
    renderPanel(webappLog, webappMessages, {
      ...webappMessages,
      data: [
        {
          ...webappMessages.data[0]!,
          answer: 'Refreshed answer',
          feedbacks: webappMessages.data[0]!.feedbacks?.filter(
            (feedback) => feedback.from_source === 'user',
          ),
        },
      ],
    })

    expect(
      await screen.findByRole('img', {
        name: 'appLog.table.header.userRate: appLog.detail.operation.like - Helpful',
      }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', {
        name: 'appLog.table.header.adminRate: appLog.detail.operation.dislike',
        pressed: true,
      }),
    )
    await waitFor(() => {
      expect(mocks.feedbackMutationFn).toHaveBeenLastCalledWith({
        body: {
          content: undefined,
          message_id: 'message-1',
          rating: null,
        },
        params: { agent_id: 'agent-1' },
      })
    })
    expect(await screen.findByText('Refreshed answer')).toBeInTheDocument()
    expect(
      screen.getByRole('button', {
        name: 'appLog.table.header.adminRate: appLog.detail.operation.like',
        pressed: false,
      }),
    ).toBeInTheDocument()
  })

  it('reports operator feedback failures without refreshing log queries', async () => {
    const user = userEvent.setup()
    mocks.feedbackMutationFn.mockRejectedValue(new Error('feedback request failed'))
    renderPanel(webappLog, webappMessages)

    await user.click(
      await screen.findByRole('button', {
        name: 'appLog.table.header.adminRate: appLog.detail.operation.dislike',
        pressed: true,
      }),
    )

    await waitFor(() => expect(mocks.toastError).toHaveBeenCalledWith('feedback request failed'))
    expect(
      screen.getByRole('button', {
        name: 'appLog.table.header.adminRate: appLog.detail.operation.dislike',
        pressed: true,
      }),
    ).toBeInTheDocument()
    expect(mocks.messagesQueryFn).toHaveBeenCalledOnce()
    expect(mocks.toastSuccess).not.toHaveBeenCalled()
  })

  it('keeps feedback disabled for workflow execution messages', async () => {
    renderPanel(workflowLog, {
      ...webappMessages,
      data: [
        {
          ...webappMessages.data[0]!,
          conversation_id: 'execution-1',
          feedback_enabled: false,
          feedbacks: [],
        },
      ],
    })

    expect(await screen.findByText('Question')).toBeInTheDocument()
    expect(screen.getByText('Answer')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /appLog.table.header.(adminRate|userRate)/ }),
    ).not.toBeInTheDocument()
    expect(mocks.feedbackMutationFn).not.toHaveBeenCalled()
  })

  it('does not render the question edit button in read-only log details', async () => {
    renderPanel(webappLog, webappMessages)

    expect(await screen.findByText('Question')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'common.operation.edit' })).not.toBeInTheDocument()
  })

  it('renders persisted thoughts and attachments for webapp messages', async () => {
    const user = userEvent.setup()
    renderPanel(webappLog, thoughtMessages)

    expect(await screen.findByText('brief.txt')).toBeInTheDocument()
    expect(screen.getByText('report.txt')).toBeInTheDocument()
    const toggle = screen.getByRole('button', {
      name: /agentV2\.agentDetail\.configure\.answer\.thinking/i,
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Inspect the workspace')).not.toBeInTheDocument()

    await user.click(toggle)

    expect(await screen.findByText('Plan the response')).toBeInTheDocument()
    expect(screen.getByText('Inspect the workspace')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /List workspace/ })).toBeInTheDocument()
  })

  it('renders persisted thoughts for workflow execution messages', async () => {
    const user = userEvent.setup()
    renderPanel(workflowLog, {
      ...thoughtMessages,
      data: [
        {
          ...thoughtMessages.data[0]!,
          conversation_id: 'execution-1',
          feedback_enabled: false,
          feedbacks: [],
          message_files: [],
        },
      ],
    })

    const toggle = await screen.findByRole('button', {
      name: /agentV2\.agentDetail\.configure\.answer\.thinking/i,
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')

    await user.click(toggle)

    expect(await screen.findByText('Plan the response')).toBeInTheDocument()
    expect(screen.getByText('Inspect the workspace')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /List workspace/ })).toBeInTheDocument()
  })
})
