// @vitest-environment node

import type {
  CallInputGap,
  CallLogExchange,
  MessageDetailResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import { describe, expect, it } from 'vite-plus/test'
import { getFormattedAgentDebugChatTree } from '../chat-history'
import { createAgentFileHistoryMessage } from './chat-history-fixtures'

describe('Agent history knowledge evidence', () => {
  it('preserves trusted receipt identity, source content and version on history reload', () => {
    const citation = {
      id: `kfs_${'a'.repeat(32)}`,
      control_space_id: '00000000-0000-4000-8000-000000000001',
      space_name: 'Docs',
      node_id: 'node',
      document_asset_id: 'doc',
      artifact_hash: 'hash',
      document_version: 2,
      parse_artifact_id: 'parse',
    }
    const message: MessageDetailResponse = {
      id: 'message',
      conversation_id: 'conversation',
      answer: `[Manual](kfs://${citation.id})`,
      query: 'Question',
      inputs: {},
      metadata: {},
      message: [],
      agent_thoughts: [],
      message_files: [],
      feedbacks: [],
      from_source: 'console',
      status: 'normal',
      answer_tokens: 1,
      message_tokens: 1,
      provider_response_latency: 0,
      retriever_resources: [
        {
          knowledge_fs_citation: citation,
          content: 'evidence',
          data_source_type: 'knowledge_fs',
          dataset_id: citation.control_space_id,
          dataset_name: 'Docs',
          document_id: 'doc',
          document_asset_id: 'doc',
          document_version: 2,
          document_name: 'Manual',
        },
      ],
    }
    const answer = getFormattedAgentDebugChatTree([message])[0]?.children?.[0]
    expect(answer?.content).toBe(message.answer)
    expect(answer?.citation?.[0]).toMatchObject({
      knowledge_fs_citation: citation,
      document_asset_id: 'doc',
      document_version: 2,
      content: 'evidence',
    })
    expect(
      getFormattedAgentDebugChatTree([{ ...message, retriever_resources: undefined }])[0]
        ?.children?.[0]?.citation,
    ).toBeUndefined()
  })
})

describe('Agent preview attachment history', () => {
  it('normalizes historical thought attachments and omits deleted message files', () => {
    const message = createAgentFileHistoryMessage()
    const answer = getFormattedAgentDebugChatTree([message])[0]?.children?.[0]
    expect(answer?.agent_thoughts?.[0]?.message_files).toEqual([
      expect.objectContaining({
        id: 'message-file',
        name: 'report.pdf',
        size: 42,
        type: 'application/pdf',
        supportFileType: 'document',
        transferMethod: 'tool_file',
        url: 'https://files.test/report.pdf?sign=report',
        uploadedId: 'tool-file',
      }),
    ])
    expect(answer?.agent_thoughts?.[0]?.message_files).toEqual(answer?.message_files)
    expect(message.agent_thoughts[0]).not.toHaveProperty('message_files')
  })
})

describe('Agent preview call history', () => {
  const message: MessageDetailResponse = {
    id: 'answer',
    conversation_id: 'conversation',
    query: 'Check delivery',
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
  }
  const call = {
    call_id: 'delivery',
    target_kind: 'dify',
    target_id: 'courier',
    target_name: 'Shipping assistant',
    target_icon: { icon_type: 'emoji', icon: '🚚', icon_background: '#D8E9FC' },
    status: 'succeeded',
    status_details: { lifecycle_status: 'succeeded' },
    created_at: '2026-12-18T02:55:37Z',
    reply_state: 'received',
  } satisfies CallLogExchange

  it('restores a call-only answer with the recorded target and input gap', () => {
    const input_gap = {
      reason: 'parent_input_unavailable',
      completed_work: 'Confirmed stock',
      missing_input: 'Delivery address',
      artifacts: [],
    } satisfies CallInputGap
    const delivery = { ...call, input_gap, output: JSON.stringify(input_gap) }
    const recorded = { ...message, agent_calls: [delivery] }
    const [question] = getFormattedAgentDebugChatTree([recorded])
    expect(question?.agent_calls).toBeUndefined()
    expect(question?.children?.[0]).toMatchObject({
      content: '',
      agent_thoughts: [],
      agent_calls: [delivery],
      isError: false,
    })
  })

  it('keeps a confirmed stop and partial output alongside malformed history entries', () => {
    const stopped = {
      ...call,
      status: 'stopped',
      status_details: { lifecycle_status: 'stopped' },
      status_message: 'Stopped because the parent run ended.',
      output: 'Partial result',
    } satisfies CallLogExchange
    const recorded = { ...message, answer: 'Partial answer', status: 'stopped' }
    // Simulate malformed history at the wire boundary without weakening the valid fixtures.
    Object.assign(recorded, {
      agent_calls: [null, { ...stopped, private_trace: 'private' }, { ...call, status: 'invalid' }],
    })
    const answer = getFormattedAgentDebugChatTree([recorded])[0]?.children?.[0]
    expect(answer).toMatchObject({
      content: 'Partial answer',
      isError: false,
      agent_calls: [stopped],
    })
    expect(answer?.agent_calls?.[0]).not.toHaveProperty('private_trace')
  })

  it.each([undefined, [], 'invalid', [null]])(
    'leaves no activity for missing or invalid calls (%j)',
    (agent_calls) => {
      const recorded = { ...message, answer: 'Ordinary answer' }
      Object.assign(recorded, { agent_calls })
      expect(getFormattedAgentDebugChatTree([recorded])[0]?.children?.[0]).toMatchObject({
        content: 'Ordinary answer',
        agent_calls: [],
      })
    },
  )
})
