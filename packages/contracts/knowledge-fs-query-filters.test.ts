import {
  zKnowledgeFsAdmittedQueryRequest as consoleStream,
  zKnowledgeFsQueryCreatePayload as consoleAdmission,
} from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import {
  zKnowledgeFsAdmittedQueryRequest as serviceStream,
  zKnowledgeFsQueryCreatePayload as serviceAdmission,
} from '@dify/contracts/api/service/zod.gen'
import { describe, expect, it } from 'vite-plus/test'

describe('generated KnowledgeFS metadata filters', () => {
  // spec: knowledge-retrieval/pass-filters-through-admission-and-streaming
  it('preserves public names and typed values through admission and streaming', () => {
    const query = {
      filters: {
        customMetadata: {
          conditions: [
            { comparisonOperator: '≥', fieldType: 'number', name: 'priority', value: 0 },
          ],
          logicalOperator: 'and',
        },
        nodeKinds: ['chunk'],
        sourceIds: ['support'],
        tags: ['policy'],
      },
      query: 'What changed?',
    }
    for (const [admission, stream] of [
      [consoleAdmission, consoleStream],
      [serviceAdmission, serviceStream],
    ] as const) {
      const admitted = admission.parse(query)
      expect(admitted).toMatchObject(query)
      expect(stream.parse({ ...admitted, knowledgeSpaceId: 'ks-1' })).toMatchObject(query)
    }
  })
})
