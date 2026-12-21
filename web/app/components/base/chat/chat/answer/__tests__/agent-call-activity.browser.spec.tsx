import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import { page } from 'vite-plus/test/browser'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { chatItem, renderChatOwner } from '../../__tests__/chat-owner-preset'
import Chat from '../../index'
import { AgentCallActivity } from '../agent-call-activity'
import { AgentRosterResponseContent } from '../agent-roster-response-content'

vi.unmock('react-i18next')

const call = {
  call_id: 'call-1',
  target_id: 'child',
  target_kind: 'dify',
  created_at: '2026-12-10T06:00:00Z',
  reply_state: 'received',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded' },
} satisfies ConsoleCallLogDetail

const snapshot = {
  ...call,
  target_name: 'Stock checker',
  target_icon: { icon_type: 'emoji', icon: '📦', icon_background: '#FFEDD5' },
}

// spec: agent-v2-conversation-runtime/keep-the-called-agent-visible
it('keeps the called Agent across preview candidate changes', async () => {
  const running = {
    ...snapshot,
    status: 'running',
    status_details: { lifecycle_status: 'running' },
    reply_state: 'pending',
  } as const
  const screen = await renderChatOwner(
    <AgentCallActivity
      calls={[running]}
      name="Renamed candidate"
      icon={{ icon_type: 'emoji', icon: '🌲' }}
      responding
    />,
  )
  const trigger = page.getByRole('button', { name: /Stock checker/ })
  await expect.element(trigger.getByText('Running')).toBeVisible()
  await expect.element(trigger.getByText('📦')).toBeVisible()
  await trigger.click()
  await screen.rerender(<AgentCallActivity calls={[snapshot]} />)
  await expect.element(trigger.getByText('📦')).toBeVisible()
})

// spec: agent-v2-conversation-runtime/keep-the-called-agent-visible
it('reopens WebApp history with each direct call’s snapshot, without a candidate lookup', async () => {
  onTestFinished(guardUnexpectedFetch())
  const stock = {
    ...snapshot,
    input: { task: 'Check stock for order PO-2048.' },
    output: '42 boxes in stock.',
  }
  const shipping = {
    ...call,
    call_id: 'call-2',
    target_id: 'courier',
    target_name: 'Shipping assistant',
    target_icon: { icon_type: 'emoji', icon: '🚚', icon_background: '#D8E9FC' },
    input: { task: 'Estimate shipping time.' },
  }
  const item = chatItem({ agent_calls: [stock, shipping], agent_thoughts: [] })
  await renderChatOwner(
    <Chat chatList={[item]} noChatInput renderAgentContent={AgentRosterResponseContent} />,
  )
  await page.getByRole('button', { name: 'Thinking' }).click()
  const stockTrigger = page.getByRole('button', { name: stock.target_name, exact: true })
  const shippingTrigger = page.getByRole('button', { name: shipping.target_name, exact: true })
  await expect.element(stockTrigger.getByText('📦')).toBeVisible()
  await expect.element(shippingTrigger.getByText('🚚')).toBeVisible()
  await stockTrigger.click()
  await expect.element(page.getByText(stock.output)).toBeVisible()
})
