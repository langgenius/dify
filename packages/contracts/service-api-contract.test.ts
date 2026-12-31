import { describe, expect, it } from 'vite-plus/test'
import { zFileResponse } from './generated/api/console/files/zod.gen.ts'
import {
  zChatPauseReasonResponse,
  zCompletionRequestPayloadWithUser,
  zHitTestingResponse,
  zParameters,
  zPostChatMessagesResponse,
  zPostCompletionMessagesResponse,
  zPostDatasetsByDatasetIdPipelineRunResponse,
  zPostWorkflowsByWorkflowIdRunResponse,
  zPostWorkflowsRunResponse,
  zWorkflowPauseReasonResponse,
} from './generated/api/service/zod.gen.ts'

describe('generated Service API schemas', () => {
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

  // spec: service-api-clients/identify-a-paused-execution
  it('preserves human input and external wait identifiers in blocking pause reasons', () => {
    const reasons = [
      { TYPE: 'human_input_required', form_version: '2', node_execution_id: 'execution-2' },
      { TYPE: 'human_input_required', form_version: '1' },
      { TYPE: 'human_input_required' },
      { TYPE: 'scheduled_pause', message: 'scheduled' },
      {
        TYPE: 'external_wait',
        wait_type: 'dify.external_agent',
        wait_id: 'invocation',
        node_execution_id: 'execution',
        execution_id: 'execution',
        frame_id: 'root',
      },
    ]

    for (const schema of [zChatPauseReasonResponse, zWorkflowPauseReasonResponse]) {
      expect(reasons.map((reason) => schema.parse(reason))).toStrictEqual(reasons)
      expect(schema.safeParse({ TYPE: 'human_input_required', form_version: 2 }).success).toBe(
        false,
      )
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
