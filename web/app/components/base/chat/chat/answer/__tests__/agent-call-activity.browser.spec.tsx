import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import { page } from 'vite-plus/test/browser'
import { renderChatOwner } from '../../__tests__/chat-owner-preset'
import { AgentCallActivity } from '../agent-call-activity'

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
