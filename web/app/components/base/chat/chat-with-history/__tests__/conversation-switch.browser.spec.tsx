import { QueryClientProvider } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { seedSystemFeatures } from '@/test/console/query-data'
import { hold, installFakeApi, route, sseResponse } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { CONVERSATION_ID_INFO, TAB_CONVERSATION_ID_INFO } from '../../constants'
import ChatWithHistory from '../index'
import { conversation, createChatHistoryTestEnvironment } from './chat-history-test-env'

async function returnToCachedConversation() {
  await page.viewport(960, 700)
  const originalUrl = window.location.href
  const url = '/chat/test-app'
  const other = { ...conversation, id: 'conversation-2', name: 'Other chat' }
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
  const first = { id: 'first', query: 'Where should I go?', answer: 'Visit Tokyo.' }
  const latest = { id: 'latest', parent_message_id: first.id, query: 'When?', answer: 'In spring.' }
  const fake = installFakeApi({
    routes: [
      route('GET', 'public', '/messages', ({ url }) => ({
        data:
          url.searchParams.get('conversation_id') === conversation.id
            ? [first]
            : [{ id: 'other', query: 'What should I read?', answer: 'Read a novel.' }],
      })),
      route('POST', 'public', '/chat-messages', () =>
        sseResponse([{ event: 'message', conversation_id: conversation.id, ...latest }]),
      ),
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
  const input = screen.getByRole('textbox')
  await expect.element(screen.getByText(first.answer)).toBeVisible()
  await input.fill(latest.query)
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByText(latest.answer)).toBeVisible()
  await screen.getByRole('button', { name: other.name }).click()
  await expect.element(screen.getByText('Read a novel.')).toBeVisible()

  const messages = fake.route('GET', 'public', '/messages')
  const history = hold(messages)
  await screen.getByRole('button', { name: conversation.name }).click()
  await history.arrived
  await expect.element(screen.getByText(latest.query)).toBeVisible()
  await expect.element(screen.getByText(latest.answer)).toBeVisible()
  return {
    screen,
    input,
    first,
    latest,
    history,
    messages,
    other,
    send: fake.route('POST', 'public', '/chat-messages'),
  }
}

// spec: webapp-runtime-and-conversations/switching-back-preserves-the-latest-exchange
it('shows the latest exchange immediately and keeps the draft when history refreshes', async () => {
  const { screen, input, first, latest, history, send } = await returnToCachedConversation()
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
  const { screen, input, first, latest, history, messages, other, send } =
    await returnToCachedConversation()
  const followUp = hold(send)
  await input.fill('Which month?')
  await userEvent.keyboard('{Enter}')
  expect((await followUp.arrived).body).toMatchObject({
    conversation_id: conversation.id,
    parent_message_id: latest.id,
  })
  followUp.resolve(
    sseResponse([
      { event: 'message', conversation_id: conversation.id, id: 'follow-up', answer: 'April.' },
    ]),
  )
  await expect.element(screen.getByText('April.')).toBeVisible()
  history.resolve({ data: [first, latest] })
  await screen.getByRole('button', { name: other.name }).click()
  await expect.element(screen.getByText('Read a novel.')).toBeVisible()
  const nextHistory = hold(messages)
  await screen.getByRole('button', { name: conversation.name }).click()
  await nextHistory.arrived
  await expect.element(screen.getByText('April.')).toBeVisible()
})
