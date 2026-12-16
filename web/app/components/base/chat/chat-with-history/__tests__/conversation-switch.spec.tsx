import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { useWebAppStore } from '@/context/web-app-context'
import { fetchChatList, fetchConversations } from '@/service/share'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { CONVERSATION_ID_INFO, TAB_CONVERSATION_ID_INFO } from '../../constants'
import ChatWithHistory from '../index'

vi.mock('@/app/components/base/markdown', () => ({
  Markdown: ({ content }: { content: string }) => <div>{content}</div>,
}))

vi.mock('@/next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => '/chat/test-app',
  useSearchParams: () => new URLSearchParams(),
  useParams: () => ({ token: 'test-app' }),
}))

vi.mock('@/service/share', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/share')>()),
  fetchChatList: vi.fn(),
  fetchConversations: vi.fn(),
}))

const { ssePost, sseGet } = vi.hoisted(() => ({
  ssePost: vi.fn<typeof import('@/service/base').ssePost>(),
  sseGet: vi.fn<typeof import('@/service/base').sseGet>(),
}))

vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  ssePost,
  sseGet,
}))

const conversation = { id: 'trip', name: 'Travel plans', inputs: {}, introduction: '' }
const other = { ...conversation, id: 'books', name: 'Reading list' }
const first = { id: 'first', query: 'Where should I go?', answer: 'Visit Tokyo.' }
const latest = { id: 'latest', parent_message_id: first.id, query: 'When?', answer: 'In spring.' }

afterEach(() => {
  localStorage.removeItem(CONVERSATION_ID_INFO)
  sessionStorage.removeItem(TAB_CONVERSATION_ID_INFO)
  vi.clearAllMocks()
})

const workflow = { task_id: 'task', workflow_run_id: 'review' }
const node = { node_id: 'approval', node_title: 'Review' }
const paused = {
  ...latest,
  id: 'paused',
  status: 'paused',
  answer: '',
  extra_contents: [
    {
      type: 'human_input',
      submitted: false,
      workflow_run_id: workflow.workflow_run_id,
      form_definition: { ...node, form_id: 'form', display_in_ui: false },
    },
  ],
}

async function openConversation(history = [first]) {
  const selection = JSON.stringify({ app: { visitor: conversation.id } })
  localStorage.setItem(CONVERSATION_ID_INFO, selection)
  sessionStorage.setItem(TAB_CONVERSATION_ID_INFO, selection)
  useWebAppStore.setState({
    appInfo: {
      app_id: 'app',
      end_user_id: 'visitor',
      site: { title: 'Travel' },
      custom_config: null,
    },
    appMeta: { tool_icons: {} },
  })
  vi.mocked(fetchConversations).mockImplementation(async (_source, _appId, _lastId, pinned) => ({
    data: pinned ? [] : [conversation, other],
    has_more: false,
    limit: 100,
  }))
  vi.mocked(fetchChatList).mockImplementation(async (id) => ({
    data:
      id === conversation.id
        ? history
        : [{ id: 'other', query: 'What should I read?', answer: 'Read a novel.' }],
  }))
  render(<ChatWithHistory />)
  await screen.findByText(first.answer)
}

async function switchAwayAndBack() {
  fireEvent.click(screen.getByTitle(other.name))
  await screen.findByText('Read a novel.')
  type History = { data: (typeof first)[] }
  let resolve!: (value: History) => void
  const pending = new Promise<History>((resolveHistory) => {
    resolve = resolveHistory
  })
  vi.mocked(fetchChatList).mockReturnValueOnce(pending)
  const before = vi.mocked(fetchChatList).mock.calls.length
  fireEvent.click(screen.getByTitle(conversation.name))
  await waitFor(() => expect(fetchChatList).toHaveBeenCalledTimes(before + 1))
  return { resolve }
}

function send(query: string) {
  const input = screen.getByRole('textbox')
  fireEvent.change(input, { target: { value: query } })
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', keyCode: 13 })
}

async function completeReply(id: string, answer: string) {
  const callbacks = ssePost.mock.calls.at(-1)![2]
  await act(async () => {
    callbacks.onData?.(answer, true, { conversationId: conversation.id, messageId: id })
    await callbacks.onCompleted?.()
  })
  await screen.findByText(answer)
}

// Switching back mounts cached history while the next request is still in flight.
describe('Reopening a cached conversation', () => {
  it('should apply refreshed history without dropping a draft or using the old parent', async () => {
    await openConversation()
    const refresh = await switchAwayAndBack()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Which month?' } })
    refresh.resolve({ data: [first, latest] })
    await screen.findByText(latest.answer)
    expect(screen.getByRole('textbox')).toHaveValue('Which month?')
    send('Which month?')
    expect(ssePost.mock.calls[0]![1].body).toMatchObject({
      conversation_id: conversation.id,
      parent_message_id: latest.id,
    })
  })

  it('should continue from the completed reply and ignore a late history response', async () => {
    await openConversation()
    send(latest.query)
    await completeReply(latest.id, latest.answer)
    const refresh = await switchAwayAndBack()
    expect(screen.getByText(latest.answer)).toBeInTheDocument()
    send('Which month?')
    expect(ssePost.mock.calls[1]![1].body).toMatchObject({
      conversation_id: conversation.id,
      parent_message_id: latest.id,
    })
    await completeReply('follow-up', 'April.')
    await act(async () => refresh.resolve({ data: [first, latest] }))
    await switchAwayAndBack()
    expect(screen.getByText('April.')).toBeInTheDocument()
  })

  it('should keep a resumed answer without subscribing to the finished workflow again', async () => {
    await openConversation([first, paused])
    await waitFor(() => expect(sseGet).toHaveBeenCalledOnce())
    const events = sseGet.mock.calls[0]![2]
    await act(async () => {
      events.onHumanInputFormFilled?.({
        ...workflow,
        event: 'human_input_form_filled',
        data: {
          ...node,
          rendered_content: 'Approved',
          action_id: 'approve',
          action_text: 'Approve',
        },
      })
      events.onData?.(latest.answer, true, {
        conversationId: conversation.id,
        messageId: paused.id,
      })
      events.onWorkflowFinished?.({
        ...workflow,
        event: 'workflow_finished',
        data: {
          id: workflow.workflow_run_id,
          workflow_id: 'workflow',
          status: 'succeeded',
          outputs: {},
          error: '',
          elapsed_time: 1,
          total_tokens: 1,
          total_steps: 1,
          created_at: 1,
          created_by: { id: 'visitor', name: 'Visitor', email: '' },
          finished_at: 2,
        },
      })
      await events.onCompleted?.()
    })
    await screen.findByText(latest.answer)
    await switchAwayAndBack()
    expect(screen.getByText(latest.answer)).toBeInTheDocument()
    expect(sseGet).toHaveBeenCalledOnce()
  })

  it('should leave the edited branch visible when an older sibling is paused', async () => {
    await openConversation([first, paused, latest])
    expect(await screen.findByText(latest.answer)).toBeInTheDocument()
    expect(sseGet).not.toHaveBeenCalled()
  })
})
