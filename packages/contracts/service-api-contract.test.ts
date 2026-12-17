import { describe, expect, it } from 'vite-plus/test'
import { zFileResponse } from './generated/api/console/files/zod.gen.ts'
import {
  zCompletionRequestPayloadWithUser,
  zHitTestingResponse,
  zParameters,
  zPostAgentLogDeletionsBody,
  zPostAgentLogDeletionsPreviewBody,
  zPostChatMessagesResponse,
  zPostCompletionMessagesResponse,
  zPostConversationLogDeletionsBody,
  zPostConversationLogDeletionsPreviewBody,
  zPostDatasetsByDatasetIdPipelineRunResponse,
  zPostWorkflowLogDeletionsBody,
  zPostWorkflowLogDeletionsPreviewBody,
  zPostWorkflowsByWorkflowIdRunResponse,
  zPostWorkflowsRunResponse,
} from './generated/api/service/zod.gen.ts'

describe('generated Service API schemas', () => {
  describe('log deletion filters', () => {
    const start = '2026-05-01T00:00:00Z'
    const end = '2026-05-31T23:59:59Z'
    const conversation = { start, end, annotation_status: 'all' }
    const workflow = { created_at__after: start, created_at__before: end, status: null }

    it.each([
      ['agent preview', zPostAgentLogDeletionsPreviewBody, { start, end }],
      ['agent creation', zPostAgentLogDeletionsBody, { start, end }],
      ['conversation preview', zPostConversationLogDeletionsPreviewBody, conversation],
      ['conversation creation', zPostConversationLogDeletionsBody, conversation],
      ['workflow preview', zPostWorkflowLogDeletionsPreviewBody, workflow],
      ['workflow creation', zPostWorkflowLogDeletionsBody, workflow],
    ] as const)('rejects unknown filters for %s', (_, schema, filters) => {
      const body = { ...filters, account_ids: [], end_user_session_ids: [] }
      expect(schema.parse(body)).toEqual(body)
      expect(schema.safeParse({ ...body, keyword: 'refund' }).success).toBe(false)
    })
  })

  it('preserves external knowledge retrieval records', () => {
    const response = {
      query: { content: 'query' },
      records: [
        { content: 'External text', title: 'Guide', score: 0.8, metadata: { source: 'remote' } },
      ],
    }

    expect(zHitTestingResponse.parse(response)).toEqual(response)
  })

  it('keeps JSON int64 values as numbers', () => {
    const result = zFileResponse.parse({
      created_at: 1_700_000_000,
      id: '00000000-0000-4000-8000-000000000001',
      name: 'example.txt',
      size: 42,
    })

    expect(result.created_at).toBe(1_700_000_000)
    expect(typeof result.created_at).toBe('number')
  })

  it('requires a source for every file transfer method', () => {
    const request = {
      inputs: {},
      query: 'hello',
      response_mode: 'blocking' as const,
      user: 'user-1',
    }

    expect(
      zCompletionRequestPayloadWithUser.safeParse({
        ...request,
        files: [
          {
            transfer_method: 'remote_url',
            type: 'image',
            url: 'https://example.com/image.png',
          },
        ],
      }).success,
    ).toBe(true)
    expect(
      zCompletionRequestPayloadWithUser.safeParse({
        ...request,
        files: [{ transfer_method: 'remote_url', type: 'image' }],
      }).success,
    ).toBe(false)
    expect(
      zCompletionRequestPayloadWithUser.safeParse({
        ...request,
        files: [
          {
            transfer_method: 'local_file',
            type: 'image',
            url: 'https://example.com/image.png',
          },
        ],
      }).success,
    ).toBe(false)
  })

  it('rejects malformed user input form items', () => {
    const parameters = {
      annotation_reply: { enabled: false },
      file_upload: { enabled: false },
      more_like_this: { enabled: false },
      opening_statement: null,
      retriever_resource: { enabled: false },
      sensitive_word_avoidance: { enabled: false },
      speech_to_text: { enabled: false },
      suggested_questions: [],
      suggested_questions_after_answer: { enabled: false },
      system_parameters: {
        audio_file_size_limit: 15,
        file_size_limit: 15,
        image_file_size_limit: 10,
        video_file_size_limit: 100,
        workflow_file_upload_limit: 10,
      },
      text_to_speech: { enabled: false },
    }

    expect(
      zParameters.safeParse({
        ...parameters,
        user_input_form: [{ 'text-input': { label: 'Topic', required: true, variable: 'topic' } }],
      }).success,
    ).toBe(true)
    expect(zParameters.safeParse({ ...parameters, user_input_form: [42] }).success).toBe(false)
    expect(
      zParameters.safeParse({
        ...parameters,
        user_input_form: [
          {
            number: { label: 'Count', variable: 'count' },
            'text-input': { label: 'Topic', variable: 'topic' },
          },
        ],
      }).success,
    ).toBe(false)
  })

  it('accepts SSE text for mixed JSON and event-stream responses', () => {
    const eventStream = 'data: {"event":"ping"}\n\n'

    for (const responseSchema of [
      zPostChatMessagesResponse,
      zPostCompletionMessagesResponse,
      zPostDatasetsByDatasetIdPipelineRunResponse,
      zPostWorkflowsByWorkflowIdRunResponse,
      zPostWorkflowsRunResponse,
    ]) {
      expect(responseSchema.safeParse(eventStream).success).toBe(true)
    }
  })

  it('accepts the published knowledge pipeline JSON response', () => {
    expect(
      zPostDatasetsByDatasetIdPipelineRunResponse.safeParse({
        batch: '20260825123456123456',
        dataset: {
          chunk_structure: 'text_model',
          description: '',
          id: 'dataset-1',
          name: 'Knowledge Base',
        },
        documents: [],
      }).success,
    ).toBe(true)
  })
})
