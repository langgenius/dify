import type { FakeRoute } from '@/test/fake-api'
import { QueryClientProvider } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { seedSystemFeatures } from '@/test/console/query-data'
import { hold, installFakeApi, pendingResponse, route, sseResponse } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { filledForm, pendingForm } from '../../chat/answer/__tests__/answer-form-preset'
import { CONVERSATION_ID_INFO, TAB_CONVERSATION_ID_INFO } from '../../constants'
import ChatWithHistory from '../index'
import { conversation, createChatHistoryTestEnvironment } from './chat-history-test-env'

const other = { ...conversation, id: 'conversation-2', name: 'Other chat' }
const first = { id: 'first', query: 'Where should I go?', answer: 'Visit Tokyo.' }
const latest = { id: 'latest', parent_message_id: first.id, query: 'When?', answer: 'In spring.' }
const second = { id: 'second', parent_message_id: first.id, query: 'By train?', answer: 'Yes.' }
const edited = { id: 'edited', query: 'Where should we go?', answer: 'Visit Osaka.' }
const workflow = {
  workflow_run_id: 'review-run',
  message_id: latest.id,
  conversation_id: conversation.id,
}
const eventsPath = '/workflow/review-run/events'

const pausedMessage = (message: typeof first) => ({
  ...message,
  answer: '',
  extra_contents: [
    {
      type: 'human_input',
      submitted: false,
      workflow_run_id: workflow.workflow_run_id,
      form_definition: pendingForm,
    },
  ],
})

async function renderConversation(history = [first], ...routes: FakeRoute[]) {
  await page.viewport(960, 700)
  const originalUrl = window.location.href
  const url = '/chat/test-app'
  const { queryClient, webAppStore } = createChatHistoryTestEnvironment({
    conversations: [conversation, other],
    sidebarCollapsed: false,
    url,
  })
  onTestFinished(() => {
    window.history.replaceState({}, '', originalUrl)
    webAppStore.setState(webAppStore.getInitialState(), true)
    localStorage.removeItem(CONVERSATION_ID_INFO)
    sessionStorage.removeItem(TAB_CONVERSATION_ID_INFO)
    localStorage.removeItem('webappSidebarCollapse')
  })
  seedSystemFeatures(queryClient)
  const fake = installFakeApi({
    routes: [
      route('GET', 'public', '/messages', ({ url }) => ({
        data:
          url.searchParams.get('conversation_id') === conversation.id
            ? history
            : [{ id: 'other', query: 'What should I read?', answer: 'Read a novel.' }],
      })),
      route('POST', 'public', '/chat-messages', () =>
        sseResponse([{ event: 'message', conversation_id: conversation.id, ...latest }]),
      ),
      ...routes,
    ],
  })
  onTestFinished(fake)
  const { NavigationProvider } = createTestNavigation({ url, params: { token: 'test-app' } })
  const screen = await render(
    <NavigationProvider>
      <QueryClientProvider client={queryClient}>
        <ChatWithHistory className="h-160" />
      </QueryClientProvider>
    </NavigationProvider>,
  )
  await expect.element(screen.getByText(first.answer)).toBeVisible()
  const messages = fake.route('GET', 'public', '/messages')
  const switchAwayAndBack = async () => {
    await screen.getByRole('button', { name: other.name }).click()
    await expect.element(screen.getByText('Read a novel.')).toBeVisible()
    const refresh = hold(messages)
    await screen.getByRole('button', { name: conversation.name }).click()
    await refresh.arrived
    return refresh
  }
  return {
    screen,
    input: screen.getByRole('textbox'),
    switchAwayAndBack,
    send: fake.route('POST', 'public', '/chat-messages'),
    fake,
  }
}

async function expectCompletedAnswer(answer: string) {
  await expect.element(page.getByText(answer)).toBeVisible()
  await expect
    .element(page.getByRole('button', { name: 'appDebug.operation.stopResponding' }))
    .not.toBeInTheDocument()
}

async function returnToCachedConversation() {
  const { screen, input, switchAwayAndBack, send } = await renderConversation()
  await input.fill(latest.query)
  await userEvent.keyboard('{Enter}')
  await expectCompletedAnswer(latest.answer)
  const history = await switchAwayAndBack()
  await expect.element(screen.getByText(latest.query)).toBeVisible()
  await expect.element(screen.getByText(latest.answer)).toBeVisible()
  return { screen, input, history, switchAwayAndBack, send }
}

// spec: webapp-runtime-and-conversations/switching-back-preserves-the-latest-exchange
it('shows the latest exchange immediately and keeps the draft when history refreshes', async () => {
  const { screen, input, history, send } = await returnToCachedConversation()
  await input.fill('Which month?')
  history.resolve({ data: [first, { ...latest, answer: 'In early spring.' }] })
  await expect.element(screen.getByText('In early spring.')).toBeVisible()
  await expect.element(input).toHaveValue('Which month?')

  const followUp = hold(send)
  await userEvent.keyboard('{Enter}')
  expect((await followUp.arrived).body).toMatchObject({
    conversation_id: conversation.id,
    parent_message_id: latest.id,
  })
})

// spec: webapp-runtime-and-conversations/switching-back-preserves-the-latest-exchange
it('continues from the cached answer while a slower history request is pending', async () => {
  const { screen, input, history, switchAwayAndBack, send } = await returnToCachedConversation()
  const followUp = hold(send)
  await input.fill('Which month?')
  await userEvent.keyboard('{Enter}')
  expect((await followUp.arrived).body).toMatchObject({
    conversation_id: conversation.id,
    parent_message_id: latest.id,
  })
  await expect
    .element(screen.getByRole('button', { name: 'appDebug.operation.stopResponding' }))
    .toBeVisible()
  followUp.resolve(
    sseResponse([
      { event: 'message', conversation_id: conversation.id, id: 'follow-up', answer: 'April.' },
    ]),
  )
  await expectCompletedAnswer('April.')
  history.resolve({ data: [first, latest] })
  await switchAwayAndBack()
  await expect.element(screen.getByText('April.')).toBeVisible()
})

// spec: webapp-runtime-and-conversations/switching-back-after-a-resumed-answer-completes
it('shows the resumed answer without reopening the finished workflow on return', async () => {
  const { screen, switchAwayAndBack, fake } = await renderConversation(
    [first, pausedMessage(latest)],
    route('GET', 'public', eventsPath, () =>
      sseResponse([
        { event: 'human_input_form_filled', ...workflow, data: filledForm },
        { event: 'message', ...workflow, ...latest },
        { event: 'workflow_finished', ...workflow, data: { status: 'succeeded' } },
      ]),
    ),
  )
  await expectCompletedAnswer(latest.answer)
  const events = fake.route('GET', 'public', eventsPath)
  events.mockImplementation(pendingResponse)
  await switchAwayAndBack()
  await expect.element(screen.getByText(latest.answer)).toBeVisible()
  await expect.element(screen.getByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  expect(events).toHaveBeenCalledOnce()
})

it('returns to the branch that got the last reply and keeps a new draft there', async () => {
  const { screen, input, switchAwayAndBack, send } = await renderConversation([
    first,
    edited,
    second,
  ])
  await input.fill(latest.query)
  await userEvent.keyboard('{Enter}')
  await expectCompletedAnswer(latest.answer)

  const history = await switchAwayAndBack()
  await expect.element(screen.getByText(latest.answer)).toBeVisible()
  await input.fill('Which month?')
  history.resolve({
    data: [
      first,
      edited,
      second,
      { ...latest, parent_message_id: second.id, answer: 'In early spring.' },
    ],
  })
  await expect.element(screen.getByText('In early spring.')).toBeVisible()

  const followUp = hold(send)
  await userEvent.keyboard('{Enter}')
  expect((await followUp.arrived).body).toMatchObject({
    query: 'Which month?',
    parent_message_id: latest.id,
  })
})

it('returns to the newest message after an older paused answer completes', async () => {
  const { screen, switchAwayAndBack } = await renderConversation(
    [first, pausedMessage(edited), latest],
    route('GET', 'public', eventsPath, () =>
      sseResponse([
        { event: 'human_input_form_filled', ...workflow, message_id: edited.id, data: filledForm },
        { event: 'message', ...workflow, message_id: edited.id, ...edited },
        { event: 'workflow_finished', ...workflow, data: { status: 'succeeded' } },
      ]),
    ),
  )
  await expect.element(screen.getByText(latest.answer)).toBeVisible()
  await screen.getByRole('button', { name: 'Next' }).click()
  await expectCompletedAnswer(edited.answer)

  await switchAwayAndBack()
  await expect.element(screen.getByText(latest.answer)).toBeVisible()
  await expect.element(screen.getByText(edited.answer)).not.toBeInTheDocument()
})

// spec: webapp-runtime-and-conversations/editing-a-paused-question-keeps-the-new-branch-visible
it('stays on the edited answer until the user selects the paused branch', async () => {
  const { screen, input, send, fake, switchAwayAndBack } = await renderConversation(
    [first],
    route('GET', 'public', eventsPath, pendingResponse),
  )
  const events = fake.route('GET', 'public', eventsPath)
  send.mockImplementationOnce(() =>
    sseResponse([
      { event: 'workflow_started', ...workflow },
      { event: 'human_input_required', ...workflow, data: pendingForm },
      { event: 'workflow_paused', ...workflow, data: { ...workflow, reasons: [] } },
    ]),
  )
  await input.fill('Review this trip')
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByRole('button', { name: 'Approve' })).toBeVisible()
  await screen.getByText('Review this trip').hover()
  await screen.getByRole('button', { name: 'common.operation.edit' }).click()
  send.mockImplementationOnce(() =>
    sseResponse([
      {
        event: 'message',
        conversation_id: conversation.id,
        id: 'revised',
        answer: 'Take the train.',
      },
    ]),
  )
  await screen.getByRole('textbox').first().fill('How should I travel?')
  await userEvent.keyboard('{Enter}')
  await expectCompletedAnswer('Take the train.')
  await expect.element(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  await switchAwayAndBack()
  await expect.element(screen.getByText('Take the train.')).toBeVisible()
  expect(events).toHaveBeenCalledOnce()

  await screen.getByRole('button', { name: 'Previous' }).click()
  await expect.element(screen.getByRole('button', { name: 'Approve' })).toBeVisible()
  await expect.poll(() => events.mock.calls.length).toBe(2)
})
