import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import agentV2 from '@/i18n/locales/ja-JP/agent-v-2.json'
import common from '@/i18n/locales/ja-JP/common.json'
import { createChatThoughtFixture } from '@/test/fixtures/chat'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { AgentRosterResponseContent } from '../answer/agent-roster-response-content'
import Chat from '../index'
import { chatItem, renderChatOwner } from './chat-owner-preset'

vi.unmock('react-i18next')

it('announces response lifecycle while the real agent renderer streams, keeping tokens out of the live region', async () => {
  await page.viewport(1000, 800)
  onTestFinished(guardUnexpectedFetch())
  const history = [chatItem({ id: 'history', content: 'Old answer' })]
  const renderer = (props: Parameters<typeof AgentRosterResponseContent>[0]) => (
    <AgentRosterResponseContent {...props} />
  )
  const screen = await renderChatOwner(
    <Chat chatList={history} noChatInput renderAgentContent={renderer} />,
  )
  const status = page.getByRole('status')
  await expect.element(status).toBeEmptyDOMElement()
  await expect.element(status).toHaveAttribute('aria-atomic', 'true')
  await expect.element(page.getByText('Old answer')).toBeVisible()
  await screen.rerender(
    <Chat chatList={history} noChatInput renderAgentContent={renderer} isResponding />,
  )
  await expect.element(status).toMatchTextContent(/^Thinking$/)
  const streaming = [
    ...history,
    chatItem({
      id: 'new',
      content: '',
      agent_response_parts: [{ type: 'message', content: 'First token' }],
    }),
  ]
  await screen.rerender(
    <Chat chatList={streaming} noChatInput renderAgentContent={renderer} isResponding />,
  )
  await expect.element(page.getByText('First token')).toBeVisible()
  await expect.element(status).toHaveTextContent('Thinking')
  await screen.rerender(
    <Chat chatList={streaming} noChatInput renderAgentContent={renderer} isResponding={false} />,
  )
  await expect.element(status).toHaveTextContent('Response ended')
  await screen.rerender(
    <Chat chatList={history} noChatInput renderAgentContent={renderer} isResponding={false} />,
  )
  await expect.element(status).toHaveTextContent('Response ended')
  await screen.rerender(
    <Chat chatList={history} noChatInput renderAgentContent={renderer} isResponding />,
  )
  await expect.element(status).toHaveTextContent('Thinking')
  await screen.rerender(<Chat chatList={[]} noChatInput isResponding />)
  await expect.element(status).not.toBeInTheDocument()
})

it('announces an active response in Japanese separately from the completed Thinking label', async () => {
  onTestFinished(guardUnexpectedFetch())
  const i18n = createInstance()
  await i18n.init({
    lng: 'ja-JP',
    keySeparator: false,
    resources: { 'ja-JP': { agentV2, common } },
  })
  const thought = createChatThoughtFixture({ thought: '在庫を確認' })
  const streaming = chatItem({ agent_response_parts: [{ type: 'thought', thought }] })
  const completed = chatItem({ agent_thoughts: [thought] })
  const chat = (responding: boolean) => (
    <I18nextProvider i18n={i18n}>
      <Chat
        chatList={[responding ? streaming : completed]}
        noChatInput
        renderAgentContent={(props) => <AgentRosterResponseContent {...props} showThoughts />}
        isResponding={responding}
      />
    </I18nextProvider>
  )
  const screen = await renderChatOwner(chat(true))
  const status = page.getByRole('status')
  await expect.element(status).toHaveTextContent('考え中...')
  await screen.rerender(chat(false))
  await expect.element(status).toHaveTextContent('応答が終了しました')
  await expect.element(page.getByRole('button', { name: /思考プロセス/ })).toBeVisible()
})
