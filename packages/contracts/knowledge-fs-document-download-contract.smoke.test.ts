import { knowledgeFs } from '@dify/contracts/api/console/knowledge-fs/orpc.gen'
import {
  zGetKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdDownloadResponse,
  zPostKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsDownloadZipBody,
  zPostKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsDownloadZipResponse,
} from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import { describe, expect, it } from 'vite-plus/test'

const { logicalDocuments } = knowledgeFs.spaces.byControlSpaceId

describe('generated KnowledgeFS document download contract', () => {
  it('exposes single and batch binary downloads', () => {
    expect(logicalDocuments.byDocumentId.download.get).toBeDefined()
    expect(logicalDocuments.downloadZip.post).toBeDefined()
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsDownloadZipBody.safeParse({
        document_ids: ['document-1', 'document-2'],
      }).success,
    ).toBe(true)
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsDownloadZipBody.safeParse({
        document_ids: [],
      }).success,
    ).toBe(false)

    const binary = new Blob(['document'])
    expect(
      zGetKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsByDocumentIdDownloadResponse.safeParse(
        binary,
      ).success,
    ).toBe(true)
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdLogicalDocumentsDownloadZipResponse.safeParse(binary)
        .success,
    ).toBe(true)
  })
})
