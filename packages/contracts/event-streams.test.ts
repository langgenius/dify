import { describe, expect, it } from 'vite-plus/test'
import { typedEventStreamOperationIds } from './event-streams.ts'

describe('API streaming contract generation', () => {
  it('detects typed pure SSE operations', () => {
    expect(
      typedEventStreamOperationIds({
        paths: {
          '/dify-builder/sessions/{session_id}': {
            get: {
              operationId: 'getSession',
              'x-dify-typed-event-stream-response': 'DifyBuilderStreamEventResponse',
              responses: {
                200: { content: { 'text/event-stream': { schema: { $ref: '#/events' } } } },
                404: { content: { 'application/json': { schema: { $ref: '#/error' } } } },
              },
            },
          },
        },
      }),
    ).toEqual(['getSession'])
  })

  it('does not rewrite untyped or mixed JSON/SSE operations', () => {
    expect(
      typedEventStreamOperationIds({
        paths: {
          '/untyped': {
            get: {
              operationId: 'getUntyped',
              responses: { 200: { content: { 'text/event-stream': {} } } },
            },
          },
          '/mixed': {
            post: {
              operationId: 'postMixed',
              'x-dify-typed-event-stream-response': 'Event',
              responses: {
                200: { content: { 'application/json': {}, 'text/event-stream': {} } },
              },
            },
          },
        },
      }),
    ).toEqual([])
  })
})
