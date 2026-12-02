import type { ChatItemInTree } from '../../types'
import type { EmbeddedChatbotContextValue } from '../context'
import type { RecordedStreamCall } from '@/test/stream-recorder'
import type { HumanInputFormData } from '@/types/workflow'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { onTestFinished } from 'vite-plus/test'
import { UserActionButtonType } from '@/app/components/workflow/nodes/human-input/types'
import { InputVarType, WorkflowRunningStatus } from '@/app/components/workflow/types'
import { AppSourceType, submitHumanInputForm } from '@/service/share'
import { submitHumanInputForm as submitInstalledHumanInput } from '@/service/workflow'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createChatConfigFixture } from '@/test/fixtures/chat'
import { createEmbeddedChatbotContextFixture } from '@/test/fixtures/embedded-chatbot'
import {
  createHumanInputFormFixture,
  createWorkflowProcessFixture,
} from '@/test/fixtures/workflow-process'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import ChatWrapper from '../chat-wrapper'
import { EmbeddedChatbotContext } from '../context'

const { sseGet, ssePost } = vi.hoisted(() => ({
  sseGet: vi.fn<RecordedStreamCall>(),
  ssePost: vi.fn<RecordedStreamCall>(),
}))

const workflowEvents = sseGet

vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  ENABLE_HITL_IM: true,
}))
vi.mock('@/next/navigation', () => ({
  useParams: () => ({ token: 'share-code' }),
  usePathname: () => '/chat/share-code',
}))
const streams = await vi.hoisted(async () => {
  const { createStreamRecorder } = await import('@/test/stream-recorder')
  return createStreamRecorder({ post: ssePost, get: sseGet })
})
vi.mock('@/service/event-stream', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/event-stream')>()),
  streamEvents: streams.streamEvents,
}))
vi.mock('@/service/workflow-events', () => ({
  workflowRunEventsRequest: streams.workflowRunEventsRequest,
}))
vi.mock('@/service/console-chat-messages', () => streams.consoleChatMessages)
vi.mock('@/service/debug', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/debug')>()),
  appCompletionMessagesSender: streams.appCompletionMessagesSender,
}))
vi.mock('@/service/share', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/share')>()),
  submitHumanInputForm: vi.fn().mockResolvedValue(undefined),
  chatMessagesSender: streams.chatMessagesSender,
}))
vi.mock('@/service/workflow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/workflow')>()),
  submitHumanInputForm: vi.fn().mockResolvedValue(undefined),
}))

const createForm = (formVersion: HumanInputFormData['form_version']): HumanInputFormData =>
  createHumanInputFormFixture({
    form_version: formVersion,
    form_token: 'form-token',
    node_title: 'Approval',
    form_content: '{{#$output.review#}}',
    inputs: [
      {
        type: InputVarType.paragraph,
        output_variable_name: 'review',
        default: { type: 'constant', value: '', selector: [] },
      },
    ],
    actions: [{ id: 'approve', title: 'Approve', button_style: UserActionButtonType.Primary }],
  })

const pausedConversation = (formVersion: HumanInputFormData['form_version']): ChatItemInTree[] => [
  {
    id: 'question',
    content: 'Please review',
    isAnswer: false,
    children: [
      {
        id: 'paused-answer',
        content: '',
        isAnswer: true,
        parentMessageId: 'question',
        workflow_run_id: 'run-1',
        workflowProcess: createWorkflowProcessFixture({ status: WorkflowRunningStatus.Paused }),
        humanInputFormDataList: [createForm(formVersion)],
      },
    ],
  },
]

const renderSubject = (
  formVersion: HumanInputFormData['form_version'],
  overrides: Partial<EmbeddedChatbotContextValue>,
) => {
  const context = createEmbeddedChatbotContextFixture({
    appId: 'app-1',
    appData: {
      app_id: 'app-1',
      mode: 'chat',
      custom_config: null,
      site: { title: 'Embedded App', input_placeholder: 'Ask the assistant' },
    },
    appMeta: { tool_icons: {} },
    appParams: createChatConfigFixture(),
    currentConversationId: 'conversation-1',
    appPrevChatList: pausedConversation(formVersion),
    ...overrides,
  })
  renderWithConsoleQuery(
    // oxlint-disable-next-line eslint-react/no-context-provider -- use-context-selector requires its Provider component.
    <EmbeddedChatbotContext.Provider value={context}>
      <ChatWrapper />
    </EmbeddedChatbotContext.Provider>,
  )
  return userEvent.setup()
}

const confirmWorkflowReady = async () => {
  await waitFor(() => expect(workflowEvents).toHaveBeenCalledOnce())
  act(() =>
    workflowEvents.mock.calls[0]![2].onWorkflowPaused?.({
      task_id: 'task-1',
      workflow_run_id: 'run-1',
      event: 'workflow_paused',
      data: { workflow_run_id: 'run-1', outputs: {}, paused_nodes: ['human-input'], reasons: [] },
    }),
  )
}

const submitVisibleForm = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.type(await screen.findByRole('textbox', { name: 'review' }), 'Approved')
  await user.click(screen.getByRole('button', { name: 'Approve' }))
}

describe('EmbeddedChatbot human-input submission', () => {
  beforeEach(() => {
    const stopGuard = guardUnexpectedFetch()
    onTestFinished(stopGuard)
  })

  it.each(['1', '2', undefined] as const)(
    'submits installed-app form version %s after the workflow stream is ready',
    async (formVersion) => {
      const user = renderSubject(formVersion, { isInstalledApp: true })
      await submitVisibleForm(user)

      expect(submitInstalledHumanInput).not.toHaveBeenCalled()
      await confirmWorkflowReady()
      await waitFor(() =>
        expect(submitInstalledHumanInput).toHaveBeenCalledExactlyOnceWith(
          'form-token',
          { inputs: { review: 'Approved' }, action: 'approve' },
          formVersion,
        ),
      )
      expect(submitHumanInputForm).not.toHaveBeenCalled()
    },
  )

  it.each(['1', '2', undefined] as const)(
    'submits public-share form version %s after the workflow stream is ready',
    async (formVersion) => {
      const user = renderSubject(formVersion, { appSourceType: AppSourceType.tryApp })
      await submitVisibleForm(user)

      expect(submitHumanInputForm).not.toHaveBeenCalled()
      await confirmWorkflowReady()
      await waitFor(() =>
        expect(submitHumanInputForm).toHaveBeenCalledExactlyOnceWith(
          'form-token',
          { inputs: { review: 'Approved' }, action: 'approve' },
          formVersion,
        ),
      )
      expect(submitInstalledHumanInput).not.toHaveBeenCalled()
    },
  )

  it.each(['1', '2', undefined] as const)(
    'submits web-app form version %s after the workflow stream is ready',
    async (formVersion) => {
      const user = renderSubject(formVersion, { appSourceType: AppSourceType.webApp })
      await submitVisibleForm(user)

      await confirmWorkflowReady()
      await waitFor(() =>
        expect(submitHumanInputForm).toHaveBeenCalledExactlyOnceWith(
          'form-token',
          { inputs: { review: 'Approved' }, action: 'approve' },
          formVersion,
        ),
      )
      expect(submitInstalledHumanInput).not.toHaveBeenCalled()
    },
  )

  it('synchronizes chat state and resumes when refreshed history adds a paused answer', async () => {
    const cachedList: ChatItemInTree[] = [
      {
        id: 'cached-question',
        content: 'Earlier question',
        isAnswer: false,
        children: [
          {
            id: 'cached-answer',
            content: 'Earlier answer',
            isAnswer: true,
            parentMessageId: 'cached-question',
          },
        ],
      },
    ]
    const refreshedList: ChatItemInTree[] = [
      {
        id: 'cached-question',
        content: 'Earlier question',
        isAnswer: false,
        children: [
          {
            id: 'cached-answer',
            content: 'Earlier answer',
            isAnswer: true,
            parentMessageId: 'cached-question',
            children: pausedConversation('2'),
          },
        ],
      },
    ]
    const baseContext = createEmbeddedChatbotContextFixture({
      appId: 'app-1',
      appData: {
        app_id: 'app-1',
        mode: 'chat',
        custom_config: null,
        site: { title: 'Embedded App', input_placeholder: 'Ask the assistant' },
      },
      appMeta: { tool_icons: {} },
      appParams: createChatConfigFixture(),
      currentConversationId: 'conversation-1',
      appSourceType: AppSourceType.webApp,
      appPrevChatList: cachedList,
    })
    const view = renderWithConsoleQuery(
      // oxlint-disable-next-line eslint-react/no-context-provider -- use-context-selector requires its Provider component.
      <EmbeddedChatbotContext.Provider value={baseContext}>
        <ChatWrapper />
      </EmbeddedChatbotContext.Provider>,
    )
    expect(screen.getByText('Earlier answer')).toBeVisible()
    expect(workflowEvents).not.toHaveBeenCalled()

    view.rerender(
      // oxlint-disable-next-line eslint-react/no-context-provider -- use-context-selector requires its Provider component.
      <EmbeddedChatbotContext.Provider
        value={{
          ...baseContext,
          appPrevChatList: refreshedList,
        }}
      >
        <ChatWrapper />
      </EmbeddedChatbotContext.Provider>,
    )

    const user = userEvent.setup()
    expect(await screen.findByText('Earlier answer')).toBeVisible()
    expect(await screen.findByText('Please review')).toBeVisible()
    await submitVisibleForm(user)
    await confirmWorkflowReady()
    await waitFor(() =>
      expect(submitHumanInputForm).toHaveBeenCalledExactlyOnceWith(
        'form-token',
        { inputs: { review: 'Approved' }, action: 'approve' },
        '2',
      ),
    )
  })
})
