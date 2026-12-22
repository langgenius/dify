import { knowledgeFs } from '@dify/contracts/api/console/knowledge-fs/orpc.gen'
import {
  zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsBody,
  zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsHeaders,
} from '@dify/contracts/api/console/knowledge-fs/zod.gen'
import { describe, expect, it } from 'vite-plus/test'

const { workflowImports } = knowledgeFs.spaces.byControlSpaceId.sources.bySourceId

describe('generated KnowledgeFS durable source import contract', () => {
  it('exposes the workflow import operation and preserves the discriminated item bodies', () => {
    expect(workflowImports.post).toBeDefined()
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsBody.safeParse({
        kind: 'online-document-import',
        items: [
          {
            pageId: 'page-1',
            providerItemId: 'page-1',
            type: 'page',
            workspaceId: 'workspace-1',
          },
        ],
      }).success,
    ).toBe(true)
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsBody.safeParse({
        kind: 'online-drive-import',
        items: [
          {
            id: 'files/runbook.pdf',
            name: 'runbook.pdf',
            providerItemId: 'files/runbook.pdf',
          },
        ],
      }).success,
    ).toBe(true)
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsBody.safeParse({
        kind: 'online-drive-import',
        items: [
          {
            pageId: 'page-1',
            providerItemId: 'page-1',
            type: 'page',
            workspaceId: 'workspace-1',
          },
        ],
      }).success,
    ).toBe(false)
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsBody.safeParse({
        kind: 'online-document-import',
        items: [
          {
            lastEditedTime: 'x'.repeat(129),
            pageId: 'page-1',
            providerItemId: 'page-1',
            type: 'page',
            workspaceId: 'workspace-1',
          },
        ],
      }).success,
    ).toBe(false)
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsHeaders.safeParse({
        'Idempotency-Key': 'short-1',
      }).success,
    ).toBe(false)
    expect(
      zPostKnowledgeFsSpacesByControlSpaceIdSourcesBySourceIdWorkflowImportsHeaders.safeParse({
        'Idempotency-Key': 'import-1',
      }).success,
    ).toBe(true)
  })
})
