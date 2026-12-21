import { page, userEvent } from 'vite-plus/test/browser'
import { AppSourceType, chatMessagesSender, stopChatMessageResponding } from '@/service/share'
import { createDeferred } from '@/test/deferred'
import { apiError, installFakeApi, route, sseResponse } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { useChat } from '../hooks'
import Chat from '../index'
import { renderChatOwner } from './chat-owner-preset'

vi.unmock('react-i18next')

const source = AppSourceType.webApp
function Conversation() {
  const { chatList, handleSend, handleStop, isResponding } = useChat(
    undefined,
    undefined,
    undefined,
    (id) => stopChatMessageResponding('', id, source),
  )
  return (
    <div className="h-96 w-full bg-background-default p-4">
      <Chat
        chatList={chatList}
        isResponding={isResponding}
        inputPlaceholder="Ask the assistant"
        onSend={(query) =>
          handleSend(chatMessagesSender(source, ''), { query }, { isPublicAPI: true })
        }
        onStopResponding={() => void handleStop()}
      />
    </div>
  )
}

it('keeps receiving text after a rejected stop and lets the user retry the same Chatflow task', async () => {
  await page.viewport(740, 410)
  const previous = window.location.href
  window.history.replaceState({}, '', '/chat/test-app')
  onTestFinished(() => {
    window.history.replaceState({}, '', previous)
  })
  const rejected = createDeferred()
  const finished = createDeferred()
  const run = {
    workflow_run_id: 'run-1',
    task_id: 'task-1',
    conversation_id: 'conversation',
    message_id: 'answer',
  }
  async function* events() {
    yield { ...run, event: 'workflow_started', data: { id: run.workflow_run_id } }
    yield { ...run, event: 'message', id: 'answer', answer: 'The warehouse has 42 boxes in stock.' }
    await rejected.promise
    yield { ...run, event: 'message', id: 'answer', answer: ' I’m checking delivery times.' }
    await finished.promise
    yield {
      ...run,
      event: 'workflow_finished',
      data: { id: run.workflow_run_id, status: 'stopped' },
    }
  }
  const stopPath = '/chat-messages/task-1/stop'
  const fake = installFakeApi({
    routes: [
      route('POST', 'public', '/chat-messages', () => sseResponse(events())),
      route('POST', 'public', stopPath, () => ({ result: 'success' })),
    ],
  })
  onTestFinished(fake)
  const stop = fake.route('POST', 'public', stopPath)
  stop.mockImplementationOnce(() => {
    throw apiError({ status: 400, message: 'Stop rejected' })
  })
  const { NavigationProvider } = createTestNavigation({
    url: '/chat/test-app',
    params: { token: 'test-app' },
  })
  await renderChatOwner(
    <NavigationProvider>
      <Conversation />
    </NavigationProvider>,
  )
  await page
    .getByPlaceholder('Ask the assistant')
    .fill('Check stock and shipping for order PO-2048.')
  await userEvent.keyboard('{Enter}')
  await expect.element(page.getByText(/42 boxes/)).toBeVisible()
  const button = page.getByRole('button', { name: 'Stop responding' })
  await button.click()
  await expect.poll(() => stop.mock.calls.length).toBe(1)
  rejected.resolve()
  await expect.element(page.getByText(/checking delivery times/)).toBeVisible()
  await expect.element(button).toBeEnabled()
  await button.click()
  await expect.element(page.getByText('Stop unconfirmed')).toBeVisible()
  await expect.element(button).not.toBeInTheDocument()
  finished.resolve()
  await expect.element(page.getByText('Stopped', { exact: true })).toBeVisible()
  await expect.element(page.getByText(/42 boxes.*checking delivery times/)).toBeVisible()
  expect(stop).toHaveBeenCalledTimes(2)
})
