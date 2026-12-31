import type { ChatItemInTree } from '../../types'
import type { ChatWithHistoryContextValue } from '../context'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { InstalledAppConnectionsState } from '@/app/components/explore/installed-app/connections/provider'
import type { ConnectionsState } from '@/app/components/share/connections/use-connections'
import type { WebAppEntryState } from '@/app/components/share/webapp-entry'
import type { AppData } from '@/models/share'
import type { RecordedStreamCall } from '@/test/stream-recorder'
import type { WorkflowFinishedResponse, WorkflowPausedResponse } from '@/types/workflow'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { registerWebAppEventTracker } from '@/app/components/base/amplitude/web-app-event'
import { InstalledAppConnectionsContext } from '@/app/components/explore/installed-app/connections/use-installed-app-connections'
import { InputVarType, WorkflowRunningStatus } from '@/app/components/workflow/types'
import {
  fetchChatList,
  fetchSuggestedQuestions,
  stopChatMessageResponding,
  submitHumanInputForm,
} from '@/service/share'
import { submitHumanInputForm as submitInstalledForm } from '@/service/workflow'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createChatConfigFixture, createChatFileFixture } from '@/test/fixtures/chat'
import {
  createHumanInputFormFixture,
  createWorkflowProcessFixture,
} from '@/test/fixtures/workflow-process'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import ChatWrapper from '../chat-wrapper'
import { ChatWithHistoryContext } from '../context'
import {
  chatConnectionEntry,
  checkedRevision,
  createChatAccountEntry,
  createChatConnections,
  selectedConnectionId,
  withChatConnections,
} from './connection-fixture'

const navigation = createTestNavigation({
  url: '/chat/test-token',
  params: { token: 'test-token' },
})
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const { sseGet, ssePost } = vi.hoisted(() => ({
  sseGet: vi.fn<RecordedStreamCall>(),
  ssePost: vi.fn<RecordedStreamCall>(),
}))

vi.mock('@/service/base', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/base')>()
  return {
    ...actual,
  }
})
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

vi.mock('@/service/share', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/share')>()
  return {
    ...actual,
    fetchChatList: vi.fn<typeof actual.fetchChatList>(),
    fetchSuggestedQuestions: vi.fn<typeof actual.fetchSuggestedQuestions>(),
    stopChatMessageResponding: vi.fn<typeof actual.stopChatMessageResponding>(),
    submitHumanInputForm: vi.fn<typeof actual.submitHumanInputForm>(),
    chatMessagesSender: streams.chatMessagesSender,
  }
})

vi.mock('@/service/workflow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/workflow')>()
  return { ...actual, submitHumanInputForm: vi.fn<typeof actual.submitHumanInputForm>() }
})

const createAppData = (overrides: Partial<AppData> = {}): AppData => ({
  app_id: 'test-app-id',
  mode: 'advanced-chat',
  custom_config: null,
  site: {
    title: 'Test Chat',
    icon_type: 'image',
    icon: 'test-icon',
    icon_url: 'https://example.com/icon.png',
  },
  ...overrides,
})

const createHistoryContextValue = (
  overrides: Partial<ChatWithHistoryContextValue> = {},
): ChatWithHistoryContextValue => ({
  appData: createAppData(),
  appMeta: { tool_icons: {} },
  appParams: createChatConfigFixture({ questionEditEnable: true }),
  currentConversationId: '1',
  currentConversationItem: { id: '1', name: 'Conversation', inputs: {}, introduction: '' },
  appPrevChatTree: [],
  newConversationInputs: {},
  newConversationInputsRef: { current: overrides.newConversationInputs ?? {} },
  inputsForms: [],
  isInstalledApp: false,
  currentChatInstanceRef: { current: { handleStop: vi.fn() } },
  setIsResponding: vi.fn(),
  setClearChatList: vi.fn(),
  conversationList: [],
  sidebarCollapseState: false,
  handleSidebarCollapse: vi.fn(),
  handlePinConversation: vi.fn(),
  handleUnpinConversation: vi.fn(),
  handleDeleteConversation: vi.fn(),
  conversationRenaming: false,
  handleRenameConversation: vi.fn(),
  handleNewConversation: vi.fn(),
  handleNewConversationInputsChange: vi.fn(),
  handleStartChat: (callback) => callback?.(),
  handleChangeConversation: vi.fn(),
  handleNewConversationCompleted: vi.fn(),
  handleFeedback: vi.fn().mockResolvedValue(undefined),
  pinnedConversationList: [],
  chatShouldReloadKey: '',
  isBelowSm: false,
  currentConversationInputs: {},
  setCurrentConversationInputs: vi.fn(),
  allInputsHidden: false,
  appId: 'test-app-id',
  ...overrides,
})

function createInstalledChatConnections(conversationId: string): InstalledAppConnectionsState {
  if (!('parameters' in chatConnectionEntry)) throw new Error('Connection entry required')
  const selections = { 'github-node': selectedConnectionId }
  return {
    installedAppId: 'installed-app-1',
    isCurrentSession: () => true,
    status: 'ready',
    error: null,
    canRun: true,
    canConfirm: true,
    confirmSelection: vi.fn().mockResolvedValue(true),
    runConfiguration: {
      connection_revision: checkedRevision,
      connections: selections,
      conversation_id: conversationId,
    },
    requirements: chatConnectionEntry.parameters.connection_requirements ?? [],
    credentials: [
      {
        id: selectedConnectionId,
        name: 'Workspace GitHub account',
        provider: 'langgenius/github/github',
        credential_type: 'oauth2',
        credential_status: 'connected',
        account_label: null,
        created_at: 1,
        updated_at: 1,
        expires_at: null,
        last_active_at: null,
        manual_revocation_required_on_expiry: false,
      },
    ],
    preflight: {
      connection_revision: checkedRevision,
      ready: true,
      connections: [
        {
          node_id: 'github-node',
          connection_id: selectedConnectionId,
          status: 'connected',
          check: null,
        },
      ],
    },
    selections,
    isMutating: false,
    checking: false,
    warningCount: 0,
    onSelect: vi.fn(),
    retry: vi.fn(),
  }
}

function renderChat(
  overrides: Partial<ChatWithHistoryContextValue> = {},
  initialConnections?: ConnectionsState | InstalledAppConnectionsState,
  entry?: WebAppEntryState,
) {
  let connections = initialConnections
  let context = createHistoryContextValue(overrides)
  const tree = () => {
    const chat = (
      <ChatWithHistoryContext value={context}>
        <ChatWrapper />
      </ChatWithHistoryContext>
    )
    if (connections && 'installedAppId' in connections)
      return (
        <InstalledAppConnectionsContext value={connections}>{chat}</InstalledAppConnectionsContext>
      )

    return withChatConnections({ state: connections, entry, children: chat })
  }
  const view = renderWithConsoleQuery(tree())
  return {
    ...view,
    context,
    updateConnections: (next: ConnectionsState | InstalledAppConnectionsState) => {
      connections = next
      view.rerender(tree())
    },
    updateContext: (next: Partial<ChatWithHistoryContextValue>) => {
      context = { ...context, ...next }
      view.rerender(tree())
    },
  }
}

const chatInput = () => screen.getByPlaceholderText(/common.chat.inputPlaceholder/)
const stream = () => vi.mocked(ssePost).mock.lastCall![2]
const events = () => vi.mocked(sseGet).mock.lastCall![2]
const sendMessage = async (user: ReturnType<typeof userEvent.setup>, message = 'Hello') => {
  await user.type(chatInput(), message)
  await user.keyboard('{Enter}')
  await waitFor(() => expect(ssePost).toHaveBeenCalled())
}

const question = (
  id: string,
  content: string,
  answerId: string,
  answer: string,
  siblingIndex = 0,
): ChatItemInTree => ({
  id,
  content,
  isAnswer: false,
  children: [
    {
      id: answerId,
      content: answer,
      isAnswer: true,
      parentMessageId: id,
      siblingIndex,
      children: [],
    },
  ],
})
const uploadedFile = (id = 'file-1', uploadedId?: string): FileEntity =>
  createChatFileFixture({
    id,
    progress: uploadedId ? 100 : 30,
    uploadedId,
  })

const pausedAnswer = (id = 'paused-answer', runId = 'workflow-1'): ChatItemInTree => ({
  id,
  isAnswer: true,
  content: '',
  siblingIndex: 0,
  workflow_run_id: runId,
  workflowProcess: createWorkflowProcessFixture({ status: WorkflowRunningStatus.Paused }),
  humanInputFormDataList: [
    createHumanInputFormFixture({
      node_title: 'Approval',
      form_content: '{{#$output.review#}}',
      inputs: [
        {
          type: InputVarType.paragraph,
          output_variable_name: 'review',
          default: { type: 'constant', value: '', selector: [] },
        },
      ],
      actions: [{ id: 'approve', title: 'Approve', button_style: 'primary' }],
    }),
  ],
})
const pausedEvent = (runId = 'workflow-1'): WorkflowPausedResponse => ({
  event: 'workflow_paused',
  task_id: 'task-1',
  workflow_run_id: runId,
  data: { workflow_run_id: runId, paused_nodes: ['human-input-1'], reasons: [], outputs: {} },
})
const finishedEvent = (runId = 'workflow-1'): WorkflowFinishedResponse => ({
  event: 'workflow_finished',
  task_id: 'task-1',
  workflow_run_id: runId,
  data: {
    id: runId,
    workflow_id: 'workflow',
    status: 'succeeded',
    outputs: {},
    error: '',
    elapsed_time: 1,
    total_tokens: 10,
    total_steps: 1,
    created_at: 1,
    finished_at: 2,
    created_by: { id: 'user-1', name: 'User', email: 'user@example.com' },
  },
})

const trackEvent = vi.fn()
let unregisterTracker: () => void
beforeEach(() => {
  vi.mocked(ssePost).mockReset().mockResolvedValue(undefined)
  vi.mocked(sseGet).mockReset().mockResolvedValue(undefined)
  vi.mocked(fetchChatList).mockReset().mockResolvedValue({ data: [] })
  vi.mocked(fetchSuggestedQuestions)
    .mockReset()
    .mockResolvedValue({ data: ['Next question'] })
  vi.mocked(stopChatMessageResponding).mockReset().mockResolvedValue({ result: 'success' })
  vi.mocked(submitHumanInputForm).mockReset().mockResolvedValue({})
  vi.mocked(submitInstalledForm).mockReset().mockResolvedValue({})
  unregisterTracker = registerWebAppEventTracker(trackEvent)
})
afterEach(() => unregisterTracker())

it('shows the app introduction before the first message and restores it for a new conversation', async () => {
  const user = userEvent.setup()
  const appData = createAppData()
  appData.site.description = 'Find useful sources for your research.'
  const { updateContext } = renderChat(
    { appData, currentConversationId: '' },
    undefined,
    createChatAccountEntry(true),
  )

  expect(screen.getByRole('heading', { level: 1, name: appData.site.title })).toBeVisible()
  expect(screen.getByText(appData.site.description)).toBeVisible()

  await sendMessage(user, 'Find research about renewable energy')

  expect(
    screen.queryByRole('heading', { level: 1, name: appData.site.title }),
  ).not.toBeInTheDocument()
  expect(screen.queryByText(appData.site.description)).not.toBeInTheDocument()
  await act(async () => {
    stream().onData?.('Here are some useful sources.', true, {
      messageId: 'research-answer',
      conversationId: 'research-conversation',
    })
    await stream().onCompleted?.()
  })
  expect(await screen.findByText('Here are some useful sources.')).toBeVisible()
  expect(screen.queryByText(appData.site.description)).not.toBeInTheDocument()

  updateContext({ currentConversationId: 'research-conversation' })
  updateContext({ currentConversationId: '' })

  expect(screen.getByRole('heading', { level: 1, name: appData.site.title })).toBeVisible()
  expect(screen.getByText(appData.site.description)).toBeVisible()
})

it('hides the app introduction while viewing history and restores it when returning to a new chat', () => {
  const appData = createAppData()
  appData.site.description = 'Find useful sources for your research.'
  const { updateContext } = renderChat(
    { appData, currentConversationId: '' },
    undefined,
    createChatAccountEntry(true),
  )

  expect(screen.getByRole('heading', { level: 1, name: appData.site.title })).toBeVisible()

  updateContext({ currentConversationId: 'saved-conversation' })

  expect(
    screen.queryByRole('heading', { level: 1, name: appData.site.title }),
  ).not.toBeInTheDocument()
  expect(screen.queryByText(appData.site.description)).not.toBeInTheDocument()

  updateContext({ currentConversationId: '' })

  expect(screen.getByRole('heading', { level: 1, name: appData.site.title })).toBeVisible()
  expect(screen.getByText(appData.site.description)).toBeVisible()
})

it('sends an opening suggestion and keeps one opening statement in the conversation', async () => {
  const user = userEvent.setup()
  const { context } = renderChat({
    currentConversationId: '',
    appParams: createChatConfigFixture({
      opening_statement: 'Welcome',
      suggested_questions: ['Ask something'],
    }),
  })
  expect(await screen.findByText('Welcome')).toBeVisible()
  await user.click(screen.getByText('Ask something'))
  await waitFor(() =>
    expect(ssePost).toHaveBeenCalledWith(
      'chat-messages',
      {
        body: expect.objectContaining({
          query: 'Ask something',
          parent_message_id: null,
          conversation_id: '',
          response_mode: 'streaming',
        }),
      },
      expect.objectContaining({ isPublicAPI: true }),
    ),
  )
  expect(screen.getAllByText('Welcome')).toHaveLength(1)
  expect(context.setIsResponding).toHaveBeenLastCalledWith(true)
  await act(async () => {
    stream().onData?.('Hello back', true, {
      messageId: 'answer-1',
      taskId: 'task-1',
      conversationId: 'new-conversation',
    })
    await stream().onCompleted?.()
  })
  expect(screen.getByText('Hello back')).toBeVisible()
  expect(context.setIsResponding).toHaveBeenLastCalledWith(false)
  expect(context.handleNewConversationCompleted).toHaveBeenCalledWith('new-conversation', undefined)
})

it.each([undefined, '', 'Conversation introduction'])(
  'renders the selected opening statement for introduction %s',
  async (introduction) => {
    renderChat({
      currentConversationId: '',
      currentConversationItem:
        introduction === undefined
          ? undefined
          : { id: '1', name: 'Conversation', inputs: {}, introduction },
      appParams: createChatConfigFixture({ opening_statement: 'Default opening statement' }),
    })
    expect(await screen.findByText(introduction || 'Default opening statement')).toBeVisible()
  },
)

it.each(['button', 'chat instance'] as const)(
  'stops the current response through the %s',
  async (action) => {
    const user = userEvent.setup()
    const { context } = renderChat()
    await sendMessage(user)
    const controller = new AbortController()
    act(() => {
      stream().getAbortController?.(controller)
      stream().onData?.('Thinking', true, { messageId: 'a1', taskId: 'task-123' })
    })
    if (action === 'button')
      await user.click(screen.getByRole('button', { name: /appDebug.operation.stopResponding/i }))
    else await act(async () => context.currentChatInstanceRef.current.handleStop())
    expect(stopChatMessageResponding).toHaveBeenCalledExactlyOnceWith(
      '',
      'task-123',
      'webApp',
      'test-app-id',
    )
    expect(controller.signal.aborted).toBe(true)
    expect(context.setIsResponding).toHaveBeenLastCalledWith(false)
  },
)

it.each([
  {
    name: 'missing required text',
    type: InputVarType.textInput,
    value: '',
    required: true,
  },
  {
    name: 'uploading file',
    type: InputVarType.singleFile,
    value: uploadedFile(),
    required: true,
  },
  {
    name: 'empty required file list',
    type: InputVarType.multiFiles,
    value: [],
    required: true,
  },
  {
    name: 'mixed uploads',
    type: InputVarType.multiFiles,
    value: [uploadedFile('1', 'uploaded-1'), uploadedFile('2')],
    required: true,
  },
])('disables the composer and blocks Enter for $name', async ({ type, value, required }) => {
  const user = userEvent.setup()
  renderChat({
    currentConversationId: '',
    inputsForms: [{ variable: 'input', label: 'Input', type, required }],
    newConversationInputs: { input: value },
    newConversationInputsRef: { current: { input: value } },
  })
  expect(chatInput()).toBeDisabled()
  await user.type(chatInput(), 'blocked{Enter}')
  expect(ssePost).not.toHaveBeenCalled()
})

it.each([
  {
    name: 'provided text',
    type: InputVarType.textInput,
    value: 'value',
    required: true,
  },
  { name: 'zero number', type: InputVarType.number, value: 0, required: true },
  {
    name: 'optional text',
    type: InputVarType.textInput,
    value: '',
    required: false,
  },
  {
    name: 'unchecked checkbox',
    type: InputVarType.checkbox,
    value: false,
    required: true,
  },
  {
    name: 'uploaded file',
    type: InputVarType.singleFile,
    value: uploadedFile('1', 'uploaded-1'),
    required: true,
  },
  {
    name: 'completed uploads',
    type: InputVarType.multiFiles,
    value: [uploadedFile('1', 'uploaded-1'), uploadedFile('2', 'uploaded-2')],
    required: true,
  },
])('enables the composer for $name', ({ type, value, required }) => {
  renderChat({
    currentConversationId: '',
    inputsForms: [{ variable: 'input', label: 'Input', type, required }],
    newConversationInputs: { input: value },
    newConversationInputsRef: { current: { input: value } },
  })
  expect(chatInput()).toBeEnabled()
})

it('keeps the composer enabled when variable inputs are hidden', () => {
  renderChat({
    currentConversationId: '',
    allInputsHidden: true,
    inputsForms: [
      { variable: 'req', label: 'Required', type: InputVarType.textInput, required: true },
    ],
  })
  expect(chatInput()).toBeEnabled()
})

async function sendAndCompleteWithMode(isNewAgent: boolean, mode: string) {
  const user = userEvent.setup()
  renderChat({ currentConversationId: '', isNewAgent })
  await sendMessage(user)
  expect(trackEvent).toHaveBeenCalledExactlyOnceWith('webapp_run', { app_mode: mode })
  await act(async () => {
    stream().onData?.('Answer', true, {
      messageId: 'a1',
      conversationId: 'new-conversation',
      event: 'message',
    })
    await stream().onCompleted?.()
  })
}

it('tracks agent-v2 sends and refreshes agent history', async () => {
  await sendAndCompleteWithMode(true, 'agent-v2')
  expect(fetchChatList).toHaveBeenCalledExactlyOnceWith('new-conversation', 'webApp', 'test-app-id')
})

it('tracks advanced-chat sends without refreshing agent history', async () => {
  await sendAndCompleteWithMode(false, 'advanced-chat')
  expect(fetchChatList).not.toHaveBeenCalled()
})

it('uses the installed-app send endpoint without web-app tracking', async () => {
  const user = userEvent.setup()
  renderChat({ isInstalledApp: true })
  await sendMessage(user)
  expect(ssePost).toHaveBeenCalledWith(
    'installed-apps/test-app-id/chat-messages',
    expect.any(Object),
    expect.objectContaining({ isPublicAPI: false }),
  )
  expect(trackEvent).not.toHaveBeenCalled()
})

async function sendAndCompleteForConversation(conversationId: string) {
  const user = userEvent.setup()
  const { context } = renderChat({ currentConversationId: conversationId })
  await sendMessage(user)
  await act(async () => {
    stream().onData?.('Answer', true, { messageId: 'a1', conversationId: 'server-conversation' })
    await stream().onCompleted?.()
  })
  return context
}

it('notifies conversation creation for a new conversation', async () => {
  const context = await sendAndCompleteForConversation('')
  expect(context.handleNewConversationCompleted).toHaveBeenCalledExactlyOnceWith(
    'server-conversation',
    undefined,
  )
})

it('does not notify conversation creation for an existing conversation', async () => {
  const context = await sendAndCompleteForConversation('existing-conversation')
  expect(context.handleNewConversationCompleted).not.toHaveBeenCalled()
})

it('shows suggested follow-ups after the server completes the answer', async () => {
  const user = userEvent.setup()
  renderChat({
    appParams: createChatConfigFixture({ suggested_questions_after_answer: { enabled: true } }),
  })
  await sendMessage(user)
  await act(async () => {
    stream().onData?.('Answer', true, { messageId: 'response-id' })
    await stream().onCompleted?.()
  })
  expect(fetchSuggestedQuestions).toHaveBeenCalledExactlyOnceWith(
    'response-id',
    'webApp',
    'test-app-id',
  )
  expect(await screen.findByText('Next question')).toBeVisible()
})

it('uses saved conversation inputs instead of the new conversation draft', async () => {
  const user = userEvent.setup()
  renderChat({
    currentConversationId: '123',
    currentConversationInputs: { test: 'saved' },
    newConversationInputs: { test: 'draft' },
  })
  await sendMessage(user, 'New message')
  expect(ssePost).toHaveBeenCalledWith(
    'chat-messages',
    {
      body: expect.objectContaining({
        inputs: { test: 'saved' },
        query: 'New message',
        conversation_id: '123',
      }),
    },
    expect.any(Object),
  )
})

it.each([true, false])(
  'sends checkbox value %s without adding unrelated input keys',
  async (agree) => {
    const user = userEvent.setup()
    renderChat({
      currentConversationId: '',
      inputsForms: [
        { variable: 'test', label: 'Text', type: InputVarType.textInput, required: false },
        { variable: 'agree', label: 'Agree', type: InputVarType.checkbox, required: false },
      ],
      newConversationInputs: { test: 'value', agree },
    })
    await sendMessage(user)
    expect(ssePost).toHaveBeenCalledWith(
      'chat-messages',
      { body: expect.objectContaining({ inputs: { test: 'value', agree } }) },
      expect.any(Object),
    )
  },
)

it('regenerates a follow-up using its preceding answer as the parent', async () => {
  const user = userEvent.setup()
  const nextQuestion = question('q1', 'Question to regenerate', 'a1', 'Answer to regenerate')
  nextQuestion.parentMessageId = 'a0'
  renderChat({
    appPrevChatTree: [
      {
        id: 'root-question',
        isAnswer: false,
        content: 'Earlier question',
        children: [
          {
            id: 'a0',
            isAnswer: true,
            content: 'Parent message',
            siblingIndex: 0,
            children: [nextQuestion],
          },
        ],
      },
    ],
  })
  await user.click(screen.getAllByRole('button', { name: 'common.operation.regenerate' }).at(-1)!)
  await waitFor(() =>
    expect(ssePost).toHaveBeenCalledWith(
      'chat-messages',
      {
        body: expect.objectContaining({
          query: 'Question to regenerate',
          parent_message_id: 'a0',
        }),
      },
      expect.any(Object),
    ),
  )
})

it('regenerates an edited question with its uploaded file', async () => {
  const user = userEvent.setup()
  const file = uploadedFile('file-q1', 'upload-q1')
  renderChat({
    appPrevChatTree: [
      { ...question('q1', 'Original question', 'a1', 'Answer'), message_files: [file] },
    ],
  })
  await user.click(screen.getByRole('button', { name: 'common.operation.edit' }))
  const edited = await screen.findByDisplayValue('Original question')
  await user.clear(edited)
  await user.type(edited, 'Edited question text')
  await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
  await waitFor(() =>
    expect(ssePost).toHaveBeenCalledWith(
      'chat-messages',
      {
        body: expect.objectContaining({
          query: 'Edited question text',
          parent_message_id: null,
          files: [
            expect.objectContaining({ upload_file_id: 'upload-q1', transfer_method: 'local_file' }),
          ],
        }),
      },
      expect.any(Object),
    ),
  )
})

it('switches the visible answer branch using the real history tree', async () => {
  const user = userEvent.setup()
  renderChat({
    appPrevChatTree: [
      question('q1', 'Original question', 'a1', 'Original answer'),
      question('q2', 'Revised question', 'a2', 'Revised answer', 1),
    ],
  })
  expect(screen.getByText('Revised answer')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Previous' }))
  expect(await screen.findByText('Original answer')).toBeVisible()
  expect(screen.queryByText('Revised answer')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Next' }))
  expect(await screen.findByText('Revised answer')).toBeVisible()
})

const branchedHistory = (newest: ChatItemInTree) => {
  const second = question('q2', 'red two', 'a2', 'You said: red two')
  second.parentMessageId = 'a1'
  second.children![0]!.children = [{ ...newest, parentMessageId: 'a2' }]
  const first = question('q1', 'red one', 'a1', 'You said: red one')
  first.children![0]!.children = [second]
  return [first, question('q1-edited', 'red EDITED', 'a1-edited', 'You said: red EDITED', 1)]
}

it('reopens on the branch with the newest message and continues that branch', async () => {
  const user = userEvent.setup()
  renderChat({
    appPrevChatTree: branchedHistory(
      question('q3', 'red three on first branch', 'a3', 'You said: red three'),
    ),
    appPrevChatTargetMessageId: 'a3',
  })

  expect(screen.getByText('You said: red three')).toBeVisible()
  expect(screen.queryByText('You said: red EDITED')).not.toBeInTheDocument()

  await sendMessage(user, 'red four')
  expect(ssePost).toHaveBeenCalledWith(
    'chat-messages',
    { body: expect.objectContaining({ query: 'red four', parent_message_id: 'a3' }) },
    expect.any(Object),
  )
})

it('keeps a draft on the open branch when a refresh brings a newer message on another branch', async () => {
  const user = userEvent.setup()
  const { updateContext } = renderChat({
    appPrevChatTree: [
      question('q1', 'red one', 'a1', 'You said: red one'),
      question('q1-edited', 'red EDITED', 'a1-edited', 'You said: red EDITED', 1),
    ],
    appPrevChatTargetMessageId: 'a1-edited',
  })
  await user.type(chatInput(), 'Explain the edited answer')

  updateContext({
    appPrevChatTree: branchedHistory(question('q3', 'red three', 'a3', 'You said: red three')),
    appPrevChatTargetMessageId: 'a3',
  })
  expect(screen.getByText('You said: red EDITED')).toBeVisible()
  expect(screen.queryByText('You said: red three')).not.toBeInTheDocument()

  await user.click(chatInput())
  await user.keyboard('{Enter}')
  await waitFor(() =>
    expect(ssePost).toHaveBeenCalledWith(
      'chat-messages',
      {
        body: expect.objectContaining({
          query: 'Explain the edited answer',
          parent_message_id: 'a1-edited',
        }),
      },
      expect.any(Object),
    ),
  )
})

it('shows the newest branch when a refresh no longer includes the open one', () => {
  const { updateContext } = renderChat({
    appPrevChatTree: [question('q1', 'red one', 'a1', 'You said: red one')],
    appPrevChatTargetMessageId: 'a1',
  })
  updateContext({
    appPrevChatTree: [
      question('q21', 'red later', 'a21', 'You said: red later'),
      question('q22', 'blue later', 'a22', 'You said: blue later', 1),
    ],
    appPrevChatTargetMessageId: 'a21',
  })
  expect(screen.getByText('You said: red later')).toBeVisible()
})

it('keeps the newest branch open while its paused workflow resumes', async () => {
  renderChat({
    appPrevChatTree: branchedHistory({
      id: 'q3',
      isAnswer: false,
      content: 'red three',
      children: [pausedAnswer()],
    }),
    appPrevChatTargetMessageId: 'paused-answer',
  })
  expect(sseGet).toHaveBeenCalledOnce()

  await act(async () => {
    events().onWorkflowStarted?.({
      event: 'workflow_started',
      task_id: 'task-1',
      workflow_run_id: 'workflow-1',
      data: { id: 'workflow-1', workflow_id: 'workflow', created_at: 1 },
      message_id: 'paused-answer',
    })
    events().onWorkflowPaused?.(pausedEvent())
  })

  expect(screen.getByRole('button', { name: 'Approve' })).toBeVisible()
  expect(screen.queryByText('You said: red EDITED')).not.toBeInTheDocument()
  expect(chatInput()).toBeDisabled()
})

it('shows an edited first question after reopening on the newest branch', async () => {
  const user = userEvent.setup()
  renderChat({
    appPrevChatTree: branchedHistory(question('q3', 'red three', 'a3', 'You said: red three')),
    appPrevChatTargetMessageId: 'a3',
  })
  await user.click(screen.getAllByRole('button', { name: 'common.operation.edit' })[0]!)
  const edited = await screen.findByDisplayValue('red one')
  await user.clear(edited)
  await user.type(edited, 'red edited again')
  await user.click(screen.getByRole('button', { name: 'common.operation.save' }))

  expect(await screen.findByText('red edited again')).toBeVisible()
  expect(screen.queryByText('You said: red three')).not.toBeInTheDocument()
})

it('resumes the deepest paused descendant, leaving the ancestor subscription unopened', () => {
  const descendant = pausedAnswer('descendant', 'descendant-run')
  const ancestor: ChatItemInTree = {
    ...pausedAnswer('ancestor', 'ancestor-run'),
    children: [{ id: 'q2', isAnswer: false, content: 'Continue', children: [descendant] }],
  }
  renderChat({
    appPrevChatTree: [{ id: 'q1', isAnswer: false, content: 'Question', children: [ancestor] }],
  })
  expect(sseGet).toHaveBeenCalledExactlyOnceWith(
    '/workflow/descendant-run/events?include_state_snapshot=true&continue_on_pause=true',
    {},
    expect.objectContaining({ isPublicAPI: true }),
  )
})

it('does not open a workflow event stream for completed history', () => {
  renderChat({ appPrevChatTree: [question('q1', 'Question', 'a1', 'Answer')] })
  expect(screen.getByText('Answer')).toBeVisible()
  expect(sseGet).not.toHaveBeenCalled()
})

async function completeResumedWorkflow(conversationId: string) {
  const { context } = renderChat({
    currentConversationId: conversationId,
    appParams: createChatConfigFixture({ suggested_questions_after_answer: { enabled: true } }),
    appPrevChatTree: [
      { id: 'q1', isAnswer: false, content: 'Question', children: [pausedAnswer()] },
    ],
  })
  await act(async () => {
    events().onData?.('Resumed answer', true, {
      messageId: 'paused-answer',
      conversationId: 'resumed-conversation',
    })
    events().onWorkflowFinished?.(finishedEvent())
    await events().onCompleted?.()
  })
  expect(screen.getByText('Resumed answer')).toBeVisible()
  expect(fetchSuggestedQuestions).toHaveBeenCalledExactlyOnceWith(
    'paused-answer',
    'webApp',
    'test-app-id',
  )
  return context
}

it('completes a resumed workflow and notifies conversation creation for a new conversation', async () => {
  const context = await completeResumedWorkflow('')
  expect(context.handleNewConversationCompleted).toHaveBeenCalledExactlyOnceWith(
    'resumed-conversation',
    'workflow-1',
  )
})

it('completes a resumed workflow without notifying conversation creation for an existing conversation', async () => {
  const context = await completeResumedWorkflow('existing-conversation')
  expect(context.handleNewConversationCompleted).not.toHaveBeenCalled()
})

it.each([false, true])(
  'waits for the workflow subscription before submitting human input (installed=%s)',
  async (isInstalledApp) => {
    const user = userEvent.setup()
    renderChat({
      isInstalledApp,
      appPrevChatTree: [
        { id: 'q1', isAnswer: false, content: 'Question', children: [pausedAnswer()] },
      ],
    })
    expect(chatInput()).toBeDisabled()
    await user.type(await screen.findByRole('textbox', { name: 'review' }), 'Approved')
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    expect(submitHumanInputForm).not.toHaveBeenCalled()
    expect(submitInstalledForm).not.toHaveBeenCalled()
    await act(async () => {
      events().onWorkflowPaused?.(pausedEvent())
    })
    const submit = isInstalledApp ? submitInstalledForm : submitHumanInputForm
    const otherSubmit = isInstalledApp ? submitHumanInputForm : submitInstalledForm
    await waitFor(() =>
      expect(submit).toHaveBeenCalledExactlyOnceWith(
        'token-1',
        {
          inputs: { review: 'Approved' },
          action: 'approve',
        },
        undefined,
      ),
    )
    expect(otherSubmit).not.toHaveBeenCalled()
  },
)

it('does not submit human input when the workflow event connection fails before becoming ready', async () => {
  const user = userEvent.setup()
  renderChat({
    appPrevChatTree: [
      { id: 'q1', isAnswer: false, content: 'Question', children: [pausedAnswer()] },
    ],
  })
  await user.type(await screen.findByRole('textbox', { name: 'review' }), 'Approved')
  await user.click(screen.getByRole('button', { name: 'Approve' }))
  await act(async () => {
    events().onError?.('Connection lost')
  })
  expect(submitHumanInputForm).not.toHaveBeenCalled()
})

it('retains a paused form and prevents resuming while required connections are unavailable', async () => {
  const user = userEvent.setup()
  const ready = createChatConnections()
  const { updateConnections } = renderChat(
    {
      appPrevChatTree: [
        { id: 'q1', isAnswer: false, content: 'Previous question', children: [pausedAnswer()] },
      ],
    },
    ready,
  )
  await act(async () => events().onWorkflowPaused?.(pausedEvent()))
  const field = await screen.findByRole('textbox', { name: 'review' })
  await user.type(field, 'Keep this review')
  updateConnections({ ...ready, canRun: false, runConfiguration: null })
  expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
  expect(field).toHaveValue('Keep this review')
  expect(screen.getByText('Previous question')).toBeVisible()
  expect(submitHumanInputForm).not.toHaveBeenCalled()

  updateConnections(ready)
  await user.click(screen.getByRole('button', { name: 'Approve' }))
  await waitFor(() =>
    expect(submitHumanInputForm).toHaveBeenCalledExactlyOnceWith(
      'token-1',
      {
        inputs: { review: 'Keep this review' },
        action: 'approve',
      },
      undefined,
    ),
  )
})

it.each(['Web App', 'installed app'])(
  'rechecks %s connections after waiting for a paused workflow subscription before submitting',
  async (source) => {
    const user = userEvent.setup()
    const isInstalledApp = source === 'installed app'
    const conversationId = '1'
    const ready = isInstalledApp
      ? createInstalledChatConnections(conversationId)
      : createChatConnections()
    const { updateConnections } = renderChat(
      {
        isInstalledApp,
        currentConversationId: conversationId,
        appPrevChatTree: [
          { id: 'q1', isAnswer: false, content: 'Question', children: [pausedAnswer()] },
        ],
      },
      ready,
    )
    const submit = isInstalledApp ? submitInstalledForm : submitHumanInputForm
    const otherSubmit = isInstalledApp ? submitHumanInputForm : submitInstalledForm
    await user.type(await screen.findByRole('textbox', { name: 'review' }), 'Keep this review')
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    expect(submit).not.toHaveBeenCalled()
    updateConnections(
      'installedAppId' in ready
        ? {
            ...ready,
            canRun: false,
            canConfirm: false,
            runConfiguration: null,
            preflight: null,
            checking: true,
          }
        : {
            ...ready,
            canRun: false,
            runConfiguration: null,
            preflight: { ...ready.preflight, status: 'checking', response: null },
          },
    )
    await act(async () => events().onWorkflowPaused?.(pausedEvent()))
    expect(submit).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: 'review' })).toHaveValue('Keep this review')

    updateConnections(ready)
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() =>
      expect(submit).toHaveBeenCalledExactlyOnceWith(
        'token-1',
        { inputs: { review: 'Keep this review' }, action: 'approve' },
        undefined,
      ),
    )
    expect(otherSubmit).not.toHaveBeenCalled()
  },
)

it.each([false, true])(
  'shows inputs before the welcome and reveals it after starting chat (mobile=%s)',
  async (isBelowSm) => {
    const user = userEvent.setup()
    renderChat({
      currentConversationId: '',
      isBelowSm,
      appParams: createChatConfigFixture({ opening_statement: 'Welcome' }),
      inputsForms: [
        { variable: 'test', label: 'Test', type: InputVarType.textInput, required: false },
      ],
    })
    expect(screen.getByText('Test')).toBeVisible()
    expect(screen.queryByText('Welcome')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'share.chat.startChat' }))
    expect(await screen.findByText('Welcome')).toBeVisible()
  },
)

it('hides the mobile variable form after entering an existing conversation', () => {
  const { updateContext } = renderChat({
    currentConversationId: '',
    isBelowSm: true,
    inputsForms: [
      { variable: 'test', label: 'Test', type: InputVarType.textInput, required: false },
    ],
  })
  expect(screen.getByText('Test')).toBeVisible()
  updateContext({ currentConversationId: '123' })
  expect(screen.queryByText('Test')).not.toBeInTheDocument()
})

it('shows the configured app image for historical answers', () => {
  // boundary: happy-dom does not load images, and the avatar shows one only after it loads.
  vi.stubGlobal(
    'Image',
    class {
      complete = true
      naturalWidth = 1
    },
  )
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  const appData = createAppData()
  appData.site.use_icon_as_answer_icon = true
  renderChat({ appData, appPrevChatTree: [question('q1', 'Question', 'a1', 'Answer')] })
  expect(document.querySelector(`img[src="${appData.site.icon_url}"]`)).toBeInTheDocument()
})

it.each([
  { icon: 'face:f000', fallbacks: 0 },
  { icon: 'face:unknown', fallbacks: 1 },
])('draws $icon as the answer avatar without printing its token', ({ icon, fallbacks }) => {
  const appData = createAppData()
  Object.assign(appData.site, {
    use_icon_as_answer_icon: true,
    icon_type: 'emoji',
    icon,
    icon_background: '#41C4AF',
    icon_url: null,
  })
  renderChat({ appData, appPrevChatTree: [question('q1', 'Question', 'a1', 'Answer')] })
  expect(screen.getByText('Answer')).toBeInTheDocument()
  expect(screen.queryByText(icon)).not.toBeInTheDocument()
  expect(screen.queryAllByText('🤖')).toHaveLength(fallbacks)
})

it.each([
  { name: 'John Doe', label: 'John Doe', initial: 'J' },
  { name: undefined, label: 'user', initial: 'U' },
])('labels the user avatar and its fallback as $label', ({ name, label, initial }) => {
  renderChat({
    appData: null,
    appMeta: null,
    initUserVariables: { avatar_url: 'https://example.com/avatar.png', name },
    appPrevChatTree: [question('q1', 'Question', 'a1', 'Answer')],
  })
  expect(screen.getByRole('img', { name: label })).toHaveTextContent(initial)
})

it('requires confirmation of restored connections without sending, then sends the checked snapshot', async () => {
  const user = userEvent.setup()
  const connections = createChatConnections()
  const { updateContext } = renderChat({ currentConversationId: '' }, connections)

  expect(screen.queryByPlaceholderText(/common.chat.inputPlaceholder/)).not.toBeInTheDocument()
  expect(ssePost).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'share.connections.setup.startUsingApp' }))
  expect(chatInput()).toBeEnabled()
  expect(ssePost).not.toHaveBeenCalled()

  await sendMessage(user, 'Find repository examples')
  expect(ssePost).toHaveBeenCalledWith(
    'chat-messages',
    {
      body: expect.objectContaining({
        connection_revision: checkedRevision,
        connections: { 'github-node': selectedConnectionId },
        conversation_id: '',
        query: 'Find repository examples',
      }),
    },
    expect.objectContaining({ isPublicAPI: true }),
  )

  connections.runConfiguration!.connections['github-node'] = 'later-selection'
  expect(ssePost.mock.calls[0]![1]).toMatchObject({
    body: { connections: { 'github-node': selectedConnectionId } },
  })
  await act(async () => {
    stream().onData?.('Repository examples', true, {
      messageId: 'answer',
      conversationId: 'created-conversation',
    })
    await stream().onCompleted?.()
  })
  updateContext({ currentConversationId: 'created-conversation' })
  expect(screen.getByText('Repository examples')).toBeVisible()
  expect(
    screen.queryByRole('button', { name: 'share.connections.setup.startUsingApp' }),
  ).not.toBeInTheDocument()
})

function renderSignInRequiredChat(description?: string) {
  if (!('parameters' in chatConnectionEntry)) throw new Error('Ready entry required')
  const state = createChatConnections({
    status: 'sign-in-required',
    canRun: false,
    runConfiguration: null,
  })
  renderChat(
    {
      currentConversationId: '',
      appData: createAppData({ site: { title: 'Sales Follow-up Assistant', description } }),
      appParams: createChatConfigFixture({ speech_to_text: { enabled: true } }),
    },
    state,
    { ...chatConnectionEntry, account: 'anonymous', showSignIn: true },
  )

  expect(screen.getByRole('heading', { level: 1, name: 'Sales Follow-up Assistant' })).toBeVisible()
  expect(screen.getByRole('region', { name: 'share.connections.required.title' })).toBeVisible()
  expect(screen.getByRole('button', { name: 'share.connections.required.signIn' })).toBeEnabled()
  const input = screen.getByPlaceholderText('share.connections.required.inputPlaceholder')
  expect(input).toBeDisabled()
  expect(screen.getByRole('button', { name: 'common.voiceInput.start' })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'common.operation.send' })).toBeDisabled()
  return input
}

it('keeps app description and a disabled composer visible when sign-in is required', async () => {
  const user = userEvent.setup()
  const description = 'Research prospects and prepare follow-up emails.'
  const input = renderSignInRequiredChat(description)
  expect(screen.getByText(description)).toBeVisible()
  await user.type(input, 'This cannot run{Enter}')
  expect(input).toHaveValue('')
  expect(ssePost).not.toHaveBeenCalled()
})

it('keeps app title and a disabled composer visible without a description when sign-in is required', async () => {
  const user = userEvent.setup()
  const input = renderSignInRequiredChat(undefined)
  await user.type(input, 'This cannot run{Enter}')
  expect(input).toHaveValue('')
  expect(ssePost).not.toHaveBeenCalled()
})

it('preserves an existing draft and blocks Enter and regeneration while connections are not ready', async () => {
  const user = userEvent.setup()
  const state = createChatConnections()
  const { updateConnections } = renderChat(
    {
      appPrevChatTree: [question('q1', 'Previous question', 'a1', 'Previous answer')],
    },
    state,
  )
  await user.type(chatInput(), 'Unsent draft')

  updateConnections({
    ...state,
    canRun: false,
    runConfiguration: null,
    preflight: { ...state.preflight, status: 'checking', response: null },
  })
  expect(chatInput()).toBeDisabled()
  expect(chatInput()).toHaveValue('Unsent draft')
  await user.keyboard('{Enter}')
  await user.click(screen.getByRole('button', { name: 'common.operation.regenerate' }))
  expect(ssePost).not.toHaveBeenCalled()

  updateConnections(state)
  expect(chatInput()).toBeEnabled()
  expect(chatInput()).toHaveValue('Unsent draft')
  await user.click(chatInput())
  expect(chatInput()).toHaveFocus()
  await user.keyboard('{Enter}')
  await waitFor(() => expect(ssePost).toHaveBeenCalled())
  expect(ssePost.mock.calls[0]![1].body).toMatchObject({
    query: 'Unsent draft',
    conversation_id: '1',
    connection_revision: checkedRevision,
    connections: { 'github-node': selectedConnectionId },
  })
})

it('omits connection fields when an App no longer has personal connection requirements', async () => {
  const state = createChatConnections({
    status: 'inactive',
    services: [],
    selections: {},
    runConfiguration: null,
  })
  renderChat({ currentConversationId: '' }, state)
  await sendMessage(userEvent.setup(), 'Use workspace credentials')
  expect(ssePost.mock.calls[0]![1].body).not.toHaveProperty('connection_revision')
  expect(ssePost.mock.calls[0]![1].body).not.toHaveProperty('connections')
})
