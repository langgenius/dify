import type {
  CallInputGap,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/agent/types.gen'
import { page } from 'vite-plus/test/browser'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { chatItem, renderChatOwner } from '../../__tests__/chat-owner-preset'
import { readHistoryAgentCalls } from '../../agent-call-history'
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
} satisfies ConsoleCallLogDetail

it('shows a queued WebApp call as running only after dispatch starts', async () => {
  const answer = (status: 'queued' | 'dispatching') => {
    const pending = {
      ...snapshot,
      status,
      status_details: { lifecycle_status: status },
      reply_state: 'pending' as const,
    }
    return <AgentRosterResponseContent item={chatItem({ agent_calls: [pending] })} responding />
  }
  const screen = await renderChatOwner(answer('queued'))
  const trigger = page.getByRole('button', { name: /Stock checker/ })
  await expect.element(trigger.getByText('Queued')).toBeVisible()
  await screen.rerender(answer('dispatching'))
  await expect.element(trigger.getByText('Running')).toBeVisible()
  await expect.element(trigger.getByText('Queued')).not.toBeInTheDocument()
})

// spec: agent-v2-conversation-runtime/show-the-original-task-on-temporary-call-logs
it('uses the original task title for a temporary call without a name', async () => {
  const task = {
    ...call,
    target_kind: 'temporary',
    task_name: '  ',
    task_title: 'Compare quotes',
  } satisfies ConsoleCallLogDetail
  const screen = await renderChatOwner(<AgentCallActivity calls={[task]} />)
  await expect.element(page.getByRole('button', { name: 'Compare quotes' })).toBeVisible()
  await screen.rerender(<AgentCallActivity calls={[{ ...task, task_name: 'Price check' }]} />)
  await expect.element(page.getByRole('button', { name: 'Price check' })).toBeVisible()
})

it('explains an unstarted preview call using the visible target and the latest reason', async () => {
  const renderCall = (reason: string) => {
    const stopped = {
      ...call,
      target_kind: 'external',
      status: 'not_executed',
      status_details: { lifecycle_status: 'not_executed', reason },
      status_message: 'The Agent did not start.',
    } as const
    return <AgentCallActivity calls={[stopped]} name="Delivery analyst" />
  }
  const screen = await renderChatOwner(renderCall('disabled'))
  await page.getByRole('button', { name: /Delivery analyst.*Not executed/ }).click()
  await expect.element(page.getByText('Delivery analyst is disabled.')).toBeVisible()
  await expect.element(page.getByText('The Agent did not start.')).not.toBeInTheDocument()
  await screen.rerender(renderCall('not_connected'))
  await expect.element(page.getByText('Delivery analyst is not connected.')).toBeVisible()
  await screen.rerender(renderCall('forbidden'))
  await expect.element(page.getByText('Access to the Agent was denied.')).toBeVisible()
  await expect.element(page.getByText(/Delivery analyst/)).not.toBeInTheDocument()
})

// spec: agent-v2-conversation-runtime/keep-the-called-agent-visible
it('preserves the admitted WebApp snapshot when a follow-up is denied', async () => {
  onTestFinished(guardUnexpectedFetch())
  const calls = readHistoryAgentCalls({
    agent_calls: [
      { ...snapshot, output: '42 boxes in stock.' },
      {
        ...call,
        call_id: 'call-2',
        previous_call_id: call.call_id,
        status: 'not_executed',
        status_details: { lifecycle_status: 'not_executed', reason: 'forbidden' },
        target_name: 'Private name',
        target_icon: { icon_type: 'emoji', icon: '🔒' },
      },
    ],
  })
  await renderChatOwner(<AgentRosterResponseContent item={chatItem({ agent_calls: calls })} />)
  await page.getByRole('button', { name: 'Thinking' }).click()
  const trigger = page.getByRole('button', { name: /Not executed/ })
  await expect.element(trigger.getByText('Stock checker')).toBeVisible()
  await expect.element(trigger.getByText('📦')).toBeVisible()
  await trigger.click()
  await expect.element(page.getByText('42 boxes in stock.')).toBeVisible()
  await expect.element(page.getByRole('note')).toHaveTextContent('Access to the Agent was denied.')
  await expect.element(page.getByText(/Private name|🔒|child/)).not.toBeInTheDocument()
})

it('keeps an individually denied call anonymous even with a cached directory entry', async () => {
  const denied = {
    ...snapshot,
    status: 'not_executed',
    status_details: { lifecycle_status: 'not_executed', reason: 'forbidden' },
  } as const
  await renderChatOwner(
    <AgentCallActivity
      calls={[denied]}
      name="Cached name"
      icon={{ icon_type: 'emoji', icon: '🔒' }}
    />,
  )
  const trigger = page.getByRole('button', { name: 'Agent Not executed' })
  await trigger.click()
  await expect.element(page.getByRole('note')).toHaveTextContent('Access to the Agent was denied.')
  await expect
    .element(page.getByText(/Stock checker|Cached name|child|📦|🔒/))
    .not.toBeInTheDocument()
})

it.each([
  ['deleted', 'The Agent did not start.', 'The Agent was deleted.'],
  ['disabled', undefined, 'The Agent is disabled.'],
  ['unknown_code', 'The request expired.', 'The request expired.'],
  [null, undefined, 'The Agent did not start.'],
])(
  'explains %s in WebApp history without inferring a target name',
  async (reason, message, text) => {
    onTestFinished(guardUnexpectedFetch())
    const calls = readHistoryAgentCalls({
      agent_calls: [
        {
          ...snapshot,
          status: 'not_executed',
          status_details: { lifecycle_status: 'not_executed', reason },
          status_message: message,
        },
      ],
    })
    await renderChatOwner(<AgentRosterResponseContent item={chatItem({ agent_calls: calls })} />)
    await page.getByRole('button', { name: 'Thinking' }).click()
    await page.getByRole('button', { name: /Not executed/ }).click()
    await expect.element(page.getByText(text)).toBeVisible()
    await expect.element(page.getByText(/Stock checker|unknown_code/)).not.toBeInTheDocument()
  },
)

// spec: agent-v2-conversation-runtime/keep-the-called-agent-visible
it('keeps the called Agent across preview candidate changes and a confirmed stop', async () => {
  const running = {
    ...snapshot,
    status: 'running',
    status_details: { lifecycle_status: 'running' },
    reply_state: 'pending',
  } as const
  const stopped = {
    ...snapshot,
    status: 'stopped',
    status_details: { lifecycle_status: 'stopped' },
    status_message: 'Stopped because the parent run ended.',
    output: 'Stock counted so far',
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
  await screen.rerender(<AgentCallActivity calls={[stopped]} />)
  await expect.element(trigger.getByText('Stopped')).toBeVisible()
  await expect.element(trigger.getByText('📦')).toBeVisible()
  const note = page.getByRole('note')
  await expect.element(note).toHaveTextContent(stopped.status_message)
  const output = page.getByText(stopped.output)
  await expect.element(output).toBeVisible()
  expect(note.element().getBoundingClientRect().top).toBeGreaterThan(
    output.element().getBoundingClientRect().bottom,
  )
})

// spec: agent-v2-conversation-runtime/keep-the-called-agent-visible
// spec: agent-v2-conversation-runtime/distinguish-a-missing-input-from-business-output
it('reopens WebApp history with each direct call’s snapshot and gap, without a candidate lookup', async () => {
  onTestFinished(guardUnexpectedFetch())
  const gap = {
    reason: 'parent_input_unavailable',
    missing_input: 'Delivery address',
    completed_work: 'Confirmed that all items are in stock.',
    artifacts: [],
  } satisfies CallInputGap
  const stock = {
    ...snapshot,
    input: { task: 'Check stock for `PO-2048`.' },
    output:
      '- **42 boxes** in stock.\n- [redacted]\n\n[Approve](https://example.com)\n\n<button data-message="confirm">Confirm</button>',
  }
  const shipping = {
    ...call,
    call_id: 'call-2',
    target_id: 'courier',
    target_name: 'Shipping assistant',
    target_icon: { icon_type: 'emoji', icon: '🚚', icon_background: '#D8E9FC' },
    input: { task: 'Estimate shipping time.' },
    input_gap: gap,
    output: JSON.stringify(gap),
  } satisfies ConsoleCallLogDetail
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
  await expect.element(page.getByRole('code')).toHaveTextContent('PO-2048')
  await expect.element(page.getByRole('listitem').getByRole('strong')).toHaveTextContent('42 boxes')
  await expect.element(page.getByText('[redacted]')).toBeVisible()
  await expect.element(page.getByText('Approve')).toBeVisible()
  await expect.element(page.getByRole('link', { name: 'Approve' })).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Confirm' })).not.toBeInTheDocument()
  await expect.element(page.getByText(/Missing information/)).not.toBeInTheDocument()
  await shippingTrigger.click()
  await expect.element(page.getByText('Missing information: Delivery address')).toBeVisible()
  await expect
    .element(page.getByText('Completed: Confirmed that all items are in stock.'))
    .toBeVisible()
  await expect.element(page.getByText(/parent_input_unavailable/)).not.toBeInTheDocument()
})

const inputGapCases: Array<[CallInputGap['reason'], string]> = [
  [
    'parent_input_unavailable',
    'Not completed: the parent agent couldn’t provide the required information',
  ],
  ['parent_input_timeout', 'Not completed: timed out waiting for the parent agent'],
  ['parent_input_unconfirmed', 'Not completed: couldn’t confirm a reply from the parent agent'],
]

// spec: agent-v2-conversation-runtime/distinguish-a-missing-input-from-business-output
it.each(inputGapCases)(
  'shows %s once and preserves identical business JSON on continuation',
  async (reason, label) => {
    const gap = {
      reason,
      missing_input: 'Which batch?',
      completed_work: 'Checked stock',
      artifacts:
        reason === 'parent_input_timeout' ? [{ name: 'report.csv', description: '**draft**' }] : [],
    }
    const output = JSON.stringify(gap)
    const first = {
      ...call,
      target_kind: 'temporary' as const,
      task_name: 'Batch check',
      input_gap: gap,
      output:
        reason === 'parent_input_timeout'
          ? [gap]
          : reason === 'parent_input_unconfirmed'
            ? gap
            : output,
      messages: [
        {
          sequence: 1,
          created_at: call.created_at,
          role: 'subagent' as const,
          type: 'progress' as const,
          payload: { text: output },
        },
      ],
    }
    const next = {
      ...call,
      target_kind: first.target_kind,
      task_name: first.task_name,
      previous_call_id: first.call_id,
      call_id: 'call-2',
      output,
    }
    const item = chatItem({ agent_calls: [first, next] })
    await renderChatOwner(<AgentRosterResponseContent item={item} />)
    await page.getByRole('button', { name: 'Thinking' }).click()
    await page.getByRole('button', { name: 'Batch check' }).click()
    const note = page.getByRole('note')
    await expect.element(note.getByText(label)).toBeVisible()
    await expect.element(note.getByText('Missing information: Which batch?')).toBeVisible()
    const completed = page.getByText('Completed: Checked stock')
    await expect.element(completed).toBeVisible()
    expect(note.element().getBoundingClientRect().top).toBeGreaterThan(
      completed.element().getBoundingClientRect().bottom,
    )
    expect(page.getByText('Artifacts', { exact: true }).elements()).toHaveLength(
      gap.artifacts.length,
    )
    expect(page.getByText(/name: report.csv/).elements()).toHaveLength(gap.artifacts.length)
    await expect.element(page.getByText(output, { exact: true })).toBeVisible()
  },
)

// spec: agent-v2-conversation-runtime/explain-external-authorization
it('keeps the provider reply and offers only confirmed authorization paths after a stop', async () => {
  const question = 'Allow access to invoices.'
  const renderCall = (available: boolean, url: string) => {
    const external: ConsoleCallLogDetail = {
      ...call,
      target_kind: 'external',
      status: 'stop_unconfirmed',
      status_details: { lifecycle_status: 'stop_unconfirmed' },
      messages: [
        {
          sequence: 1,
          created_at: call.created_at,
          role: 'subagent',
          type: 'authorization_required',
          payload: {
            kind: 'authorization_required',
            question,
            path_available: available,
            authorization_url: url,
          },
        },
      ],
    }
    return <AgentCallActivity calls={[external]} name="Billing" />
  }
  const url = 'https://billing.example/authorize'
  const screen = await renderChatOwner(renderCall(true, url))
  await page.getByRole('button', { name: /Billing/ }).click()
  const link = page.getByRole('link', { name: /Authorize/ })
  await expect.element(page.getByText(question)).toBeVisible()
  await expect.element(page.getByText(/Authorize, then try again/)).toBeVisible()
  await expect.element(link).toHaveAttribute('href', url)
  await expect.element(link).toHaveAttribute('target', '_blank')
  await expect.element(link).toHaveAttribute('rel', 'noopener noreferrer')
  for (const [available, path] of [
    [false, url],
    [true, 'javascript:void(0)'],
    [true, 'https://user@billing.example/'],
  ] as const) {
    await screen.rerender(renderCall(available, path))
    await expect.element(page.getByText('Try again once access is granted')).toBeVisible()
    await expect
      .element(page.getByText('This call has ended. Start a new call after authorization.'))
      .toBeVisible()
    await expect.element(link).not.toBeInTheDocument()
  }
})

it('keeps checked and unchecked tasks distinct without enabling embedded controls', async () => {
  onTestFinished(guardUnexpectedFetch())
  const output = [
    '- [x] Ship',
    '- [ ] Ship',
    '- Plain <input type="checkbox" checked>',
    '',
    '<form><input type="text"><button>Submit</button></form>',
    '',
    '![Receipt](data:image/png;base64,AA==)',
  ].join('\n')
  await renderChatOwner(<AgentCallActivity calls={[{ ...snapshot, output }]} />)
  await page.getByRole('button', { name: snapshot.target_name }).click()
  const items = page.getByRole('listitem')
  await expect.element(items.nth(0)).toHaveTextContent('☑ Ship')
  await expect.element(items.nth(1)).toHaveTextContent('☐ Ship')
  await expect.element(items.nth(2)).toMatchTextContent(/^Plain$/)
  await expect.element(page.getByRole('checkbox')).not.toBeInTheDocument()
  await expect.element(page.getByRole('textbox')).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Submit' })).not.toBeInTheDocument()
  await expect.element(page.getByRole('img', { name: 'Receipt' })).not.toBeInTheDocument()
})

it('shows a static reply table without copy, download or fullscreen controls', async () => {
  const output = '| Stock |\n| --- |\n| 42 boxes |'
  await renderChatOwner(<AgentCallActivity calls={[{ ...snapshot, output }]} />)
  await page.getByRole('button', { name: snapshot.target_name }).click()
  const table = page.getByRole('table')
  await expect.element(table.getByRole('columnheader', { name: 'Stock' })).toBeVisible()
  await expect.element(table.getByRole('cell', { name: '42 boxes' })).toBeVisible()
  await table.hover()
  await expect
    .element(page.getByRole('button', { name: /Copy table|Download table|View fullscreen/ }))
    .not.toBeInTheDocument()
})
