import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { TEST_AGENT_ID } from '@/test/console/ids'
import { setupFakeApi } from '@/test/fake-api'
import {
  createChatAnnotationFixture,
  createChatConfigFixture,
  createChatThoughtFixture,
} from '@/test/fixtures/chat'
import { chatItem, renderChatOwner } from '../../__tests__/chat-owner-preset'
import { AgentCallActivity } from '../agent-call-activity'
import { AgentRosterResponseContent } from '../agent-roster-response-content'
import Answer from '../index'

vi.unmock('react-i18next')

const downloadBlob = vi.hoisted(() => vi.fn<typeof import('@/utils/download').downloadBlob>())
// boundary: the shared download helper owns native browser download delivery.
vi.mock('@/utils/download', () => ({ downloadBlob }))

const fileRoute = {
  get: () => new Blob(['week,8'], { type: 'application/octet-stream' }),
}
const fake = setupFakeApi({
  console: {
    agent: {
      byAgentId: {
        logs: {
          byConversationId: {
            messages: {
              byMessageId: {
                agentCalls: {
                  get: () => ({ page: { items: [] } }),
                  byCallId: { files: { byFileId: fileRoute } },
                },
              },
            },
          },
        },
      },
    },
  },
})

beforeEach(async () => {
  await page.viewport(1000, 800)
})

it('replaces the visible answer with saved annotations, including an intentionally empty answer', async () => {
  const item = chatItem({ content: 'Original answer' })
  const screen = await renderChatOwner(<Answer item={item} question="Question" index={0} />)
  await expect.element(page.getByText('Original answer')).toBeVisible()
  await screen.rerender(
    <Answer
      item={{ ...item, annotation: createChatAnnotationFixture('Edited answer') }}
      question="Question"
      index={0}
    />,
  )
  await expect.element(page.getByText('Edited answer')).toBeVisible()
  await expect.element(page.getByText('Original answer')).not.toBeInTheDocument()
  await expect.element(page.getByText('Answer edited by Editor')).toBeVisible()
  await screen.rerender(
    <Answer
      item={{ ...item, annotation: createChatAnnotationFixture('') }}
      question="Question"
      index={0}
    />,
  )
  await expect.element(page.getByText('Edited answer')).not.toBeInTheDocument()
  await expect.element(page.getByText('Original answer')).not.toBeInTheDocument()
})

it('tells the user why an answer failed, falling back to a generic reason', async () => {
  const item = chatItem({ content: '', isError: true, errorMessage: 'Provider is not installed.' })
  const screen = await renderChatOwner(<Answer item={item} question="Question" index={0} />)
  await expect.element(page.getByRole('alert')).toHaveTextContent('Provider is not installed.')

  await screen.rerender(
    <Answer item={{ ...item, errorMessage: undefined }} question="Question" index={0} />,
  )
  await expect.element(page.getByRole('alert')).toHaveTextContent('Action failed')
})

it.each(['\\\\server\\share\\file.txt', '`\\\\server\\share\\file.txt`', '\\not-a-unc'])(
  'preserves readable backslashes in the actual answer: %s',
  async (content) => {
    await renderChatOwner(<Answer item={chatItem({ content })} question="Question" index={0} />)
    const text = page.getByText(content.startsWith('`') ? content.slice(1, -1) : content, {
      exact: true,
    })
    await expect.element(text).toBeVisible()
    const element = text.element()
    const bounds = element.getBoundingClientRect()
    expect(bounds.width).toBeGreaterThan(0)
    expect(bounds.right).toBeLessThanOrEqual(window.innerWidth)
  },
)

it('shows thoughts through the default renderer before answer text arrives', async () => {
  await renderChatOwner(
    <Answer
      item={chatItem({
        content: '',
        agent_thoughts: [createChatThoughtFixture({ thought: 'Thinking about the request' })],
      })}
      question="Question"
      index={0}
    />,
  )
  await expect.element(page.getByText('Thinking about the request')).toBeVisible()
})

it('passes thought visibility to the actual custom agent renderer for response-part-only answers', async () => {
  const item = chatItem({
    content: '',
    agent_response_parts: [
      { type: 'thought', thought: createChatThoughtFixture({ thought: 'Public reasoning' }) },
      { type: 'message', content: 'Streamed answer' },
    ],
  })
  const renderer = (props: Parameters<typeof AgentRosterResponseContent>[0]) => (
    <AgentRosterResponseContent {...props} />
  )
  const screen = await renderChatOwner(
    <Answer
      item={item}
      question="Question"
      index={0}
      renderAgentContent={renderer}
      responding
      config={createChatConfigFixture({ show_thoughts: { enabled: true } })}
    />,
  )
  await expect.element(page.getByText('Public reasoning')).toBeVisible()
  await expect.element(page.getByText('Streamed answer')).toBeVisible()
  await screen.rerender(
    <Answer
      item={item}
      question="Question"
      index={0}
      renderAgentContent={renderer}
      responding
      config={createChatConfigFixture({ show_thoughts: { enabled: false } })}
    />,
  )
  await expect.element(page.getByText('Public reasoning')).not.toBeInTheDocument()
  await expect.element(page.getByText('Streamed answer')).toBeVisible()
})

it('keeps the rendered answer when a reply without activity completes', async () => {
  const renderAnswer = (item: ReturnType<typeof chatItem>, responding: boolean) => (
    <Answer
      item={item}
      question="Question"
      index={0}
      renderAgentContent={AgentRosterResponseContent}
      responding={responding}
    />
  )
  const screen = await renderChatOwner(
    renderAnswer(
      chatItem({
        content: 'Direct answer',
        agent_response_parts: [{ type: 'message', content: 'Direct answer' }],
      }),
      true,
    ),
  )
  const answer = page.getByText('Direct answer', { exact: true })
  await expect.element(answer).toBeVisible()
  const streamedElement = answer.element()

  await screen.rerender(renderAnswer(chatItem({ content: 'Direct answer' }), false))

  expect(answer.element()).toBe(streamedElement)
})

it('exposes response metadata on real pointer hover', async () => {
  await renderChatOwner(
    <Answer
      item={chatItem({
        more: { latency: 1.5, tokens: 1200, time: '2026-01-01', tokens_per_second: 20 },
      })}
      question="Question"
      index={0}
    />,
  )
  const metadata = page.getByText('20 tokens/s', { exact: true })
  await expect.element(metadata).toBeInTheDocument()
  const summary = page.getByTestId('more-container')
  await expect.element(summary).toBeInTheDocument()
  await userEvent.unhover(document.body)
  await expect.poll(() => getComputedStyle(summary.element()).opacity).toBe('0')
  await page.getByText('An answer', { exact: true }).hover()
  await expect.poll(() => getComputedStyle(summary.element()).opacity).toBe('1')
  await expect.element(page.getByText(/1\.5s/)).toBeVisible()
  await expect.element(page.getByText('Token spent 1,200')).toBeVisible()
})

it('updates an expanded delegated Agent call while the turn runs and keeps an unconfirmed stop afterward', async () => {
  const conversationId = '019a0000-0000-7000-8000-000000000002'
  const messageId = '019a0000-0000-7000-8000-000000000003'
  const fileId = '019a0000-0000-7000-8000-000000000004'
  const call: ConsoleCallLogDetail = {
    call_id: '019a0000-0000-7000-8000-000000000005',
    target_id: 'inventory-agent',
    target_kind: 'external',
    created_at: '2026-12-10T06:00:00Z',
    reply_state: 'pending',
    status: 'queued',
    status_details: { lifecycle_status: 'queued' },
    input: 'Verify the six-week delivery commitment.',
  }
  const item = chatItem({
    content: '',
    agent_calls: [call],
    agent_response_parts: [{ type: 'agent_call', callId: call.call_id }],
  })
  const renderer = (props: Parameters<typeof AgentRosterResponseContent>[0]) => (
    <AgentRosterResponseContent
      {...props}
      renderAgentCall={(calls, responding) => (
        <AgentCallActivity
          calls={calls}
          messageSource={{
            agent_id: TEST_AGENT_ID,
            conversation_id: conversationId,
            message_id: messageId,
          }}
          name="Delivery analyst"
          responding={responding}
        />
      )}
    />
  )
  const renderAnswer = (nextItem: typeof item, responding = true) => (
    <Answer
      item={nextItem}
      question="Question"
      index={0}
      renderAgentContent={renderer}
      responding={responding}
    />
  )
  const screen = await renderChatOwner(renderAnswer(item))
  const trigger = page.getByRole('button', { name: /Delivery analyst/ })
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect.element(trigger.getByText('Queued')).toBeVisible()
  await expect.element(trigger.getByText('Running')).not.toBeInTheDocument()
  await expect.element(page.getByText('External', { exact: true })).toBeVisible()
  await trigger.click()
  await expect.element(page.getByText('Verify the six-week delivery commitment.')).toBeVisible()

  for (const status of ['dispatching', 'running'] as const) {
    await screen.rerender(
      renderAnswer({
        ...item,
        agent_calls: [{ ...call, status, status_details: { lifecycle_status: status } }],
      }),
    )
    await expect.element(trigger.getByText('Running', { exact: true })).toBeVisible()
  }

  const completedCall: ConsoleCallLogDetail = {
    ...call,
    reply_state: 'received',
    status: 'stop_unconfirmed',
    status_details: { lifecycle_status: 'stop_unconfirmed' },
    output: 'The remaining units arrive in week 8.',
    files: [
      {
        reference: 'file-1',
        name: 'delivery-evidence.csv',
        mime_type: 'text/csv',
        size: 38,
        availability: 'available',
        download_url: `/console/api/agent/${TEST_AGENT_ID}/logs/${conversationId}/messages/${messageId}/agent-calls/${call.call_id}/files/${fileId}`,
        variable_name: 'evidence',
        variable_type: 'array[file]',
      },
    ],
    messages: [
      {
        created_at: '2026-12-10T06:00:02Z',
        role: 'parent',
        type: 'supplement',
        sequence: 1,
        payload: 'Also check air freight.',
      },
    ],
  }
  const message = fake.console.agent.byAgentId.logs.byConversationId.messages.byMessageId
  message.agentCalls.get.mockReturnValue({ detail: completedCall })
  const streamedCall = {
    ...completedCall,
    status_message: 'A stop was requested, but no confirmation was received.',
    files: completedCall.files?.map((file) => ({ ...file, download_url: undefined })),
  }
  await screen.rerender(renderAnswer({ ...item, agent_calls: [streamedCall] }))
  await expect.element(trigger).toHaveAttribute('aria-expanded', 'true')
  await expect.element(trigger.getByText('Stop unconfirmed', { exact: true })).toBeVisible()
  await expect.element(trigger.getByText('Running', { exact: true })).not.toBeInTheDocument()
  await expect.element(page.getByText('Follow-up', { exact: true })).toBeVisible()
  await expect.element(page.getByText('Also check air freight.')).toBeVisible()
  await expect.element(page.getByText('The remaining units arrive in week 8.')).toBeVisible()
  await expect.element(page.getByText('array[file]', { exact: true })).toBeVisible()
  const file = page.getByRole('button', { name: 'Download delivery-evidence.csv' })
  const note = page.getByRole('note')
  await expect.element(file).toBeVisible()
  await expect.element(note).toHaveTextContent(streamedCall.status_message)
  expect(note.element().getBoundingClientRect().top).toBeGreaterThan(
    file.element().getBoundingClientRect().bottom,
  )
  await file.click()
  await expect
    .poll(() => downloadBlob)
    .toHaveBeenCalledExactlyOnceWith({
      data: expect.any(Blob),
      fileName: 'delivery-evidence.csv',
    })
  expect(await downloadBlob.mock.calls[0]![0].data.text()).toBe('week,8')
  expect(message.agentCalls.get).toHaveBeenCalledWith({
    params: { agent_id: TEST_AGENT_ID, conversation_id: conversationId, message_id: messageId },
    query: expect.objectContaining({ call_id: call.call_id, view: 'handoff' }),
  })
  expect(message.agentCalls.byCallId.files.byFileId.get).toHaveBeenCalledExactlyOnceWith({
    params: {
      agent_id: TEST_AGENT_ID,
      conversation_id: conversationId,
      message_id: messageId,
      call_id: call.call_id,
      file_id: fileId,
    },
  })

  await screen.rerender(
    renderAnswer(
      {
        ...item,
        content: 'The revised order is ready.',
        agent_calls: [completedCall],
        agent_response_parts: undefined,
      },
      false,
    ),
  )
  await expect.element(page.getByText('The revised order is ready.')).toBeVisible()
  await page.getByRole('button', { name: 'Thinking' }).click()
  await expect.element(trigger).toBeVisible()
  await expect.element(trigger.getByText('Stop unconfirmed', { exact: true })).toBeVisible()
  await trigger.click()
  await expect.element(page.getByText('The remaining units arrive in week 8.')).toBeVisible()
})

it('shows failed native calls during the turn and leaves successful calls unlabeled', async () => {
  const failedCall: ConsoleCallLogDetail = {
    call_id: 'call-1',
    target_id: 'inventory-agent',
    target_kind: 'dify',
    created_at: '2026-12-10T06:00:00Z',
    reply_state: 'no_reply',
    status: 'failed',
    status_details: { lifecycle_status: 'failed' },
    error_message: 'The model provider rate limit was reached.',
    input: 'Check inventory levels.',
  }
  const succeededCall: ConsoleCallLogDetail = {
    ...failedCall,
    call_id: 'call-2',
    target_id: 'ordering-agent',
    reply_state: 'received',
    status: 'succeeded',
    status_details: { lifecycle_status: 'succeeded' },
    input: 'Check open orders.',
    output: 'There are two open orders.',
  }
  const item = chatItem({
    content: '',
    agent_calls: [failedCall, succeededCall],
    agent_response_parts: [failedCall, succeededCall].map(({ call_id }) => ({
      type: 'agent_call',
      callId: call_id,
    })),
  })

  await renderChatOwner(
    <Answer
      item={item}
      question="Question"
      index={0}
      renderAgentContent={AgentRosterResponseContent}
      responding
    />,
  )

  await expect.element(page.getByRole('button', { name: /inventory-agent Failed/ })).toBeVisible()
  await expect.element(page.getByRole('button', { name: /ordering-agent$/ })).toBeVisible()
  await page.getByRole('button', { name: /inventory-agent Failed/ }).click()
  const note = page.getByRole('note')
  await expect.element(note).toHaveTextContent('The model provider rate limit was reached.')
  expect(note.element().getBoundingClientRect().top).toBeGreaterThan(
    page.getByText('Check inventory levels.').element().getBoundingClientRect().bottom,
  )
})
