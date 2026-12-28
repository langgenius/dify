// @vitest-environment node

import { SupportUploadFileTypes } from '@/app/components/workflow/types'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { TransferMethod } from '@/types/app'
import { buildInitialFeatures, buildTriggerStatusMap, coerceReplayUserInputs } from '../utils'

describe('workflow-app utils', () => {
  it.each([
    { statement: 'Hello', questions: [], enabled: true },
    { statement: '', questions: ['What can you do?'], enabled: true },
    { statement: '', questions: [], enabled: false },
    { statement: '   ', questions: ['   '], enabled: false },
  ])(
    'should derive opening enabled=$enabled from "$statement" and $questions',
    ({ statement, questions, enabled }) => {
      expect(
        buildInitialFeatures(
          {
            opening_statement: statement,
            suggested_questions: questions,
          },
          undefined,
        ).opening,
      ).toEqual({
        enabled,
        opening_statement: statement,
        suggested_questions: questions,
      })
    },
  )

  it('should map trigger statuses to enabled and disabled states', () => {
    expect(
      buildTriggerStatusMap([
        { node_id: 'node-1', status: 'enabled' },
        { node_id: 'node-2', status: 'disabled' },
        { node_id: 'node-3', status: 'paused' },
      ]),
    ).toEqual({
      'node-1': 'enabled',
      'node-2': 'disabled',
      'node-3': 'disabled',
    })
  })

  it('should coerce replay run inputs, omit sys keys, and stringify complex values', () => {
    expect(
      coerceReplayUserInputs({
        'sys.query': 'hidden',
        query: 'hello',
        count: 3,
        enabled: true,
        nullable: null,
        metadata: { nested: true },
      }),
    ).toEqual({
      query: 'hello',
      count: 3,
      enabled: true,
      nullable: '',
      metadata: '{"nested":true}',
    })
    expect(coerceReplayUserInputs('invalid')).toBeNull()
    expect(coerceReplayUserInputs(null)).toBeNull()
  })

  it('preserves upload settings and explicit feature flags', () => {
    const result = buildInitialFeatures(
      {
        file_upload: {
          enabled: true,
          allowed_file_types: [SupportUploadFileTypes.image],
          allowed_file_extensions: ['.png'],
          allowed_file_upload_methods: [TransferMethod.local_file],
          number_limits: 2,
          image: {
            enabled: true,
            number_limits: 5,
            transfer_methods: [TransferMethod.remote_url],
          },
        },
        opening_statement: 'hello',
        suggested_questions: ['Q1'],
        suggested_questions_after_answer: { enabled: true },
        speech_to_text: { enabled: true },
        text_to_speech: { enabled: true },
        retriever_resource: { enabled: true },
        sensitive_word_avoidance: { enabled: true },
      },
      createFileUploadConfigFixture({ image_file_size_limit: 8 }),
    )

    expect(result).toMatchObject({
      file: {
        enabled: true,
        allowed_file_types: [SupportUploadFileTypes.image],
        allowed_file_extensions: ['.png'],
        allowed_file_upload_methods: [TransferMethod.local_file],
        number_limits: 2,
        fileUploadConfig: { image_file_size_limit: 8 },
        image: {
          enabled: true,
          number_limits: 5,
          transfer_methods: [TransferMethod.remote_url],
        },
      },
      opening: {
        enabled: true,
        opening_statement: 'hello',
        suggested_questions: ['Q1'],
      },
      suggested: { enabled: true },
      speech2text: { enabled: true },
      text2speech: { enabled: true },
      citation: { enabled: true },
      moderation: { enabled: true },
    })
  })
})
