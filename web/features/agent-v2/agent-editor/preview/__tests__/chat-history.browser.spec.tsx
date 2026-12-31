import { page } from 'vite-plus/test/browser'
import { renderChatOwner } from '@/app/components/base/chat/chat/__tests__/chat-owner-preset'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import { consoleQuery } from '@/service/console'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { installFakeApi, route } from '@/test/fake-api'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { getFormattedAgentDebugChatTree } from '../chat-history'
import { createAgentFileHistoryMessage } from './chat-history-fixtures'

vi.unmock('react-i18next')

const conversationId = '00000000-0000-4000-8000-000000000002'
const call = {
  call_id: 'call-1',
  target_id: 'stock',
  target_kind: 'dify',
  target_name: 'Stock checker',
  target_icon: { icon_type: 'emoji', icon: '📦', icon_background: '#FFEDD5' },
  created_at: '2026-12-18T02:55:37Z',
  reply_state: 'received',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded' },
  input: { task: 'Check stock for order **PO-2048**.' },
  output: '- In stock: `42` boxes\n- On hold: 3 boxes',
}

it('shows an operable report attachment when historical Agent tool activity is expanded', async () => {
  onTestFinished(guardUnexpectedFetch())
  const downloads: { name: string; url: string }[] = []
  // boundary: prevent external navigation while observing the real download anchor.
  const captureDownload = (event: MouseEvent) => {
    if (event.target instanceof HTMLAnchorElement && event.target.download) {
      event.preventDefault()
      downloads.push({ name: event.target.download, url: event.target.href })
    }
  }
  document.addEventListener('click', captureDownload, true)
  onTestFinished(() => document.removeEventListener('click', captureDownload, true))
  const answer = getFormattedAgentDebugChatTree([createAgentFileHistoryMessage()])[0]?.children?.[0]
  if (!answer) throw new Error('Expected a historical Agent answer')
  const screen = await renderChatOwner(<AgentRosterResponseContent item={answer} />)

  await screen.getByRole('button', { name: 'Thinking', exact: true }).click()
  const report = screen.getByRole('button', { name: 'report.pdf', exact: true })
  await expect.element(report).toBeVisible()
  await report.hover()
  await screen.getByRole('button', { name: 'Download', exact: true }).click()
  expect(downloads).toEqual([
    { name: 'report.pdf', url: 'https://files.test/report.pdf?sign=report&as_attachment=true' },
  ])
})

it('shows Thinking for a reopened preview answer containing only a call from the Console response', async () => {
  // The deployed history response includes agent_calls ahead of the generated schema.
  // Serve the raw HTTP body so the actual Console client handles the additional fields.
  onTestFinished(
    installFakeApi({
      routes: [
        route('GET', 'console', `/agent/${TEST_AGENT_ID}/chat-messages`, () => ({
          data: [
            {
              id: 'answer',
              conversation_id: conversationId,
              query: 'Check stock',
              answer: '',
              inputs: {},
              metadata: {},
              message: [],
              agent_thoughts: [],
              message_files: [],
              feedbacks: [],
              from_source: 'console',
              status: 'normal',
              answer_tokens: 0,
              message_tokens: 1,
              provider_response_latency: 0,
              agent_calls: [call],
            },
          ],
          has_more: false,
          limit: 20,
        })),
      ],
    }),
  )
  const client = createConsoleQueryClient()
  onTestFinished(() => client.clear())
  const history = await client.query(
    consoleQuery.agent.byAgentId.chatMessages.get.queryOptions({
      input: { params: { agent_id: TEST_AGENT_ID }, query: { conversation_id: conversationId } },
    }),
  )
  const item = getFormattedAgentDebugChatTree(history.data)[0]!.children![0]!
  expect(item.agent_calls).toMatchObject([call])
  await page.viewport(590, 240)
  await renderChatOwner(
    <div className="w-full bg-background-default p-5">
      <AgentRosterResponseContent item={item} />
    </div>,
  )
  const thinking = page.getByRole('button', { name: 'Thinking' })
  await expect.element(thinking).toHaveAttribute('aria-expanded', 'false')
  await thinking.click()
  await page.getByRole('button', { name: /stock/i }).click()
  await expect.element(page.getByRole('strong')).toHaveTextContent('PO-2048')
  const stock = page.getByRole('listitem').filter({ hasText: 'In stock' })
  await expect.element(stock.getByRole('code')).toHaveTextContent('42')
})
