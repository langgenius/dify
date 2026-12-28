import { apiError } from '@/test/fake-api'
import {
  createLogMessage,
  createMessageList,
  createThought,
  firstCall,
  MESSAGE_ID_1,
  MESSAGE_ID_2,
  MESSAGE_ID_3,
  renderDetailPanel,
} from './log-detail-fixtures'

vi.unmock('react-i18next')

it('explains an unstarted call with the readable target name in Agent logs', async () => {
  const call = {
    ...firstCall,
    status: 'not_executed',
    status_details: { lifecycle_status: 'not_executed', reason: 'deleted' },
  } as const
  const screen = await renderDetailPanel(
    createMessageList([createLogMessage({ id: MESSAGE_ID_1 })]),
    ({ query }) =>
      query?.call_id
        ? { detail: { ...call, input: { task: 'Check delivery' } } }
        : { page: { items: [call] } },
  )
  await screen.getByRole('button', { name: /Thinking/ }).click()
  await screen.getByRole('button', { name: /Delivery analyst.*Not executed/ }).click()
  const note = screen.getByRole('note')
  await expect.element(note).toHaveTextContent('Delivery analyst was deleted.')
  expect(note.element().getBoundingClientRect().top).toBeGreaterThan(
    screen.getByText('Check delivery').element().getBoundingClientRect().bottom,
  )
})

// spec: agent-v2-conversation-runtime/inspect-calls-across-turns
it('orders recorded calls with thoughts and tools, isolates turns and pages exchanges independently', async () => {
  const secondCall = {
    ...firstCall,
    call_id: '019a0000-0000-7000-8000-000000000302',
    previous_call_id: firstCall.call_id,
    created_at: '2026-12-14T02:00:04Z',
  }
  const start = Date.parse(firstCall.created_at) / 1000
  const screen = await renderDetailPanel(
    createMessageList([
      createLogMessage({
        id: MESSAGE_ID_1,
        answer: 'First result',
        agent_thoughts: [
          createThought({
            id: 'before',
            position: 1,
            thought: 'Checking delivery',
            created_at: start - 1,
          }),
          createThought({ id: 'after', position: 2, tool: 'inventory', created_at: start + 1 }),
        ],
      }),
      createLogMessage({ id: MESSAGE_ID_2, answer: 'Calls only', latency: 2 }),
      createLogMessage({ id: MESSAGE_ID_3, answer: 'Still readable', latency: 3 }),
    ]),
    ({ params, query }) => {
      if (params.message_id === MESSAGE_ID_3) throw apiError({ status: 403, message: 'Forbidden' })
      if (params.message_id === MESSAGE_ID_1) return { page: { items: [firstCall] } }
      if (query?.call_id === secondCall.call_id)
        return {
          detail: {
            ...secondCall,
            input: { task: 'Repeat check' },
            output: { text: 'Second result' },
            messages: [
              {
                sequence: query.after_sequence ? 2 : 1,
                created_at: secondCall.created_at,
                type: 'progress',
                role: 'subagent',
                payload: query.after_sequence ? 'Later update' : 'Early update',
              },
            ],
            has_more: !query.after_sequence,
            next_sequence: 1,
          },
        }
      if (query?.after_call_id === firstCall.call_id)
        return { page: { items: [firstCall, secondCall] } }
      return { page: { items: [firstCall], next_call_id: firstCall.call_id } }
    },
  )
  const first = screen.getByRole('button', { name: 'Thinking · 1s' })
  const second = screen.getByRole('button', { name: 'Thinking · 2s' })
  await expect.element(second).toHaveAttribute('aria-expanded', 'false')
  await expect.element(screen.getByText('Still readable')).toBeVisible()
  expect(screen.getByRole('button', { name: /^Thinking/ }).elements()).toHaveLength(2)
  await first.click()
  const analysts = screen.getByRole('button', { name: /Delivery analyst/ })
  await expect.element(analysts).toBeVisible()
  const before = screen.getByText('Checking delivery').element()
  const after = screen.getByText('inventory').element()
  expect(
    before.compareDocumentPosition(analysts.element()) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(
    analysts.element().compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  await first.click()
  await second.click()
  await screen.getByRole('button', { name: 'Load more', exact: true }).click()
  await expect.poll(() => analysts.elements().length).toBe(2)
  await analysts.nth(1).click()
  await expect.element(screen.getByText('Repeat check')).toBeVisible()
  await expect.element(screen.getByText('Early update')).toBeVisible()
  await screen.getByRole('button', { name: 'Load More', exact: true }).click()
  await expect.element(screen.getByText('Later update')).toBeVisible()
  await expect.element(screen.getByText('Early update')).toBeVisible()
  await expect.element(screen.getByText('Second result')).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .not.toBeInTheDocument()
})

it('renders the recorded task and reply as read-only Markdown', async () => {
  const screen = await renderDetailPanel(
    createMessageList([createLogMessage({ id: MESSAGE_ID_1 })]),
    ({ query }) =>
      query?.call_id
        ? {
            detail: {
              ...firstCall,
              input: { task: 'Check the **discount**.' },
              output: { text: '- Apply `0.5%` to the order.' },
            },
          }
        : { page: { items: [firstCall] } },
  )
  await screen.getByRole('button', { name: 'Thinking · 1s' }).click()
  await screen.getByRole('button', { name: /Delivery analyst/ }).click()
  await expect.element(screen.getByRole('strong')).toHaveTextContent('discount')
  await expect.element(screen.getByRole('listitem').getByRole('code')).toHaveTextContent('0.5%')
})
