import { knowledgeFs } from '@dify/contracts/api/console/knowledge-fs/orpc.gen'
import {
  zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdBody,
  zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdHeaders,
  zKnowledgeFsDocumentDeletePayload,
} from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import { logicalDocuments as serviceLogicalDocuments } from '@dify/contracts/api/service/orpc.gen'
import {
  zDeleteKnowledgeFsSpacesByControlSpaceIdDocumentsByDocumentIdBody as zServiceAssetDeleteBody,
  zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdBody as zServiceLogicalDeleteBody,
  zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdHeaders as zServiceLogicalDeleteHeaders,
} from '@dify/contracts/api/service/zod.gen'
import { describe, expect, it } from 'vite-plus/test'

const { logicalDocuments } = knowledgeFs.spaces.byControlSpaceId

describe('generated KnowledgeFS logical document deletion contract', () => {
  it('exposes logical document deletion with revision and idempotency guards', () => {
    expect(logicalDocuments.byDocumentId.delete).toBeDefined()
    expect(
      zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdBody.safeParse({
        expectedRevision: 1,
      }).success,
    ).toBe(true)
    expect(
      zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdBody.safeParse({
        expectedRevision: 0,
      }).success,
    ).toBe(true)
    expect(
      zKnowledgeFsDocumentDeletePayload.safeParse({
        expectedRevision: 0,
      }).success,
    ).toBe(false)
    expect(
      zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdHeaders.safeParse({
        'Idempotency-Key': 'short-1',
      }).success,
    ).toBe(false)
    expect(
      zDeleteKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdHeaders.safeParse({
        'Idempotency-Key': 'logical-delete-1',
      }).success,
    ).toBe(true)
  })

  it('exposes the same logical deletion target through the Service API', () => {
    expect(serviceLogicalDocuments.byDocumentId.delete).toBeDefined()
    expect(zServiceLogicalDeleteBody.safeParse({ expectedRevision: 0 }).success).toBe(true)
    expect(zServiceAssetDeleteBody.safeParse({ expectedRevision: 0 }).success).toBe(false)
    expect(
      zServiceLogicalDeleteHeaders.safeParse({ 'Idempotency-Key': 'logical-delete-1' }).success,
    ).toBe(true)
  })
})
