// @vitest-environment node

import { readHistoryAgentCalls } from '../agent-call-history'

const call = {
  call_id: 'call-1',
  target_id: 'courier',
  target_kind: 'dify',
  created_at: '2026-12-18T02:55:37Z',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded' },
  reply_state: 'received',
}

const gap = {
  reason: 'parent_input_unavailable',
  completed_work: 'Stock checked',
  missing_input: 'Delivery address',
  artifacts: [{ name: 'stock.csv' }],
}

it.each([
  { icon_type: 'emoji', icon: '🚚', icon_background: '#D8E9FC' },
  { icon_type: 'emoji', icon: 'face:f000:teal', icon_background: '#ECF2F9' },
  { icon_type: 'image', icon: null, icon_url: '/files/icon?signature=example' },
  { icon_type: 'link', icon: 'https://example.com/icon.png', icon_url: null },
])('retains the recorded $icon_type icon and name without unrelated fields', (icon) => {
  const [restored] = readHistoryAgentCalls({
    agent_calls: [
      {
        ...call,
        target_name: 'Shipping assistant',
        target_icon: { ...icon, extra: true },
        internal_trace: { state: 'available' },
        extra: true,
      },
    ],
  })
  expect(restored).toMatchObject({ ...call, target_name: 'Shipping assistant' })
  expect(restored?.target_icon).toEqual(icon)
  expect(restored).not.toHaveProperty('internal_trace')
  expect(restored).not.toHaveProperty('extra')
})

it.each(['parent_input_unavailable', 'parent_input_timeout', 'parent_input_unconfirmed'])(
  'preserves the %s projection without inferring it from a later business reply',
  (reason) => {
    const input_gap = { ...gap, reason }
    const output = JSON.stringify(input_gap)
    const [first, next] = readHistoryAgentCalls({
      agent_calls: [
        { ...call, target_kind: 'temporary', input_gap, output },
        { ...call, call_id: 'call-2', previous_call_id: call.call_id, output },
      ],
    })
    expect(first).toMatchObject({ input_gap, output })
    expect(next?.output).toBe(output)
    expect(next).not.toHaveProperty('input_gap')
  },
)

it('skips invalid calls and discards malformed optional fields without losing the exchange', () => {
  const calls = readHistoryAgentCalls({
    agent_calls: [
      { ...call, status: 'unknown' },
      {
        ...call,
        target_name: 42,
        target_icon: { icon_type: 'vector', icon: 'box' },
        input_gap: { ...gap, reason: 'unknown' },
        status_message: { message: 'invalid' },
        output: '42 boxes',
      },
    ],
  })
  expect(calls).toHaveLength(1)
  expect(calls[0]).toMatchObject({ ...call, output: '42 boxes' })
  for (const field of ['target_name', 'target_icon', 'input_gap', 'status_message'])
    expect(calls[0]).not.toHaveProperty(field)
})

it.each([
  { icon_type: 'image', icon_url: 'javascript:alert(1)' },
  { icon_type: 'emoji', icon: '📦', icon_url: 'javascript:alert(1)' },
  { icon_type: 'emoji', icon: '📦', icon_background: '#F37200/#ECF2F9' },
  { icon_type: 'link', icon: 'https://example.com/[redacted]' },
  { icon_type: 'link', icon: 'https://user@example.com/icon.png' },
  { icon_type: 'link', icon: 'https://example.com/icon.png?token=private' },
])('drops unsafe $icon_type addresses without losing the recorded target', (target_icon) => {
  const [restored] = readHistoryAgentCalls({
    agent_calls: [{ ...call, target_name: 'Courier', target_icon }],
  })
  expect(restored?.target_name).toBe('Courier')
  expect(restored).not.toHaveProperty('target_icon')
})

it('keeps the task, output and recorded identity when optional message fields are malformed', () => {
  const [restored] = readHistoryAgentCalls({
    agent_calls: [
      {
        ...call,
        task_title: 42,
        messages: [{ sequence: 'invalid' }],
        last_sequence: 'old',
        target_name: 'Shipping assistant',
        input: { task: 'Check stock' },
        output: 'In stock',
      },
    ],
  })
  expect(restored).toMatchObject({
    ...call,
    target_name: 'Shipping assistant',
    input: { task: 'Check stock' },
    output: 'In stock',
  })
  expect(restored?.messages).toBeUndefined()
  expect(restored?.task_title).toBeUndefined()
})
