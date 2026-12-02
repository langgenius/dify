import type { MutationFunctionContext } from '@tanstack/react-query'
import { QueryClient } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { createDeferred } from '@/test/deferred'

type MutationCallback = (...args: unknown[]) => unknown

const clients: QueryClient[] = []

afterEach(() => {
  for (const client of clients.splice(0)) client.clear()
  vi.restoreAllMocks()
  vi.doUnmock('@/utils/client')
})

const setup = async () => {
  vi.resetModules()
  vi.doMock('@/utils/client', () => ({ isClient: true, isServer: false }))
  const { consoleQuery } = await import('@/service/console')
  const client = new QueryClient()
  clients.push(client)
  const context: MutationFunctionContext = { client, meta: undefined }
  const mutate = (options: { onMutate?: unknown }, variables: unknown) =>
    (options.onMutate as MutationCallback)(variables, context)
  const fail = (
    options: { onError?: unknown },
    error: unknown,
    variables: unknown,
    snapshot: unknown,
  ) => (options.onError as MutationCallback)(error, variables, snapshot, context)
  return {
    client,
    consoleQuery,
    fail,
    mutate,
  }
}

describe('dataset document status optimistic policies', () => {
  const datasetId = 'dataset-1'

  const createDoc = (
    id: string,
    overrides: Partial<{
      enabled: boolean
      archived: boolean
      display_status: string
      indexing_status: string
    }> = {},
  ) => ({
    id,
    name: `${id}.txt`,
    enabled: true,
    archived: false,
    display_status: 'available',
    indexing_status: 'completed',
    ...overrides,
  })

  it('optimistically updates both list and detail caches on status changes and rolls back on failure', async () => {
    const { client, consoleQuery, fail, mutate } = await setup()
    const listKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
      input: { params: { dataset_id: datasetId }, query: { page: 1, limit: 10 } },
    })
    const detailKey = consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.queryKey({
      input: {
        params: { dataset_id: datasetId, document_id: 'doc-1' },
        query: { metadata: 'without' },
      },
    })
    const doc1 = createDoc('doc-1')
    const doc2 = createDoc('doc-2')
    client.setQueryData(listKey, {
      data: [doc1, doc2],
      total: 2,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)
    client.setQueryData(detailKey, doc1 as never)

    const cancelQueries = vi.spyOn(client, 'cancelQueries')
    const staleRead = createDeferred<unknown>()
    const pendingRead = client
      .query({ queryKey: listKey, queryFn: () => staleRead.promise, staleTime: 0 })
      .catch(() => undefined)

    const options =
      consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
    const variables = {
      params: { dataset_id: datasetId, action: 'archive' as const },
      query: { document_id: ['doc-1'] },
    }
    const snapshot = await mutate(options, variables)
    staleRead.resolve({ data: [doc1, doc2], total: 2, page: 1, limit: 10, has_more: false })
    await pendingRead

    expect(cancelQueries).toHaveBeenCalled()
    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        { id: 'doc-1', enabled: true, archived: true, display_status: 'archived' },
        { id: 'doc-2', enabled: true, archived: false, display_status: 'available' },
      ],
    })
    expect(client.getQueryData(detailKey)).toMatchObject({
      id: 'doc-1',
      enabled: true,
      archived: true,
      display_status: 'archived',
    })

    await fail(options, new Error('Archive failed'), variables, snapshot)

    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        { id: 'doc-1', enabled: true, archived: false, display_status: 'available' },
        { id: 'doc-2', enabled: true, archived: false, display_status: 'available' },
      ],
    })
    expect(client.getQueryData(detailKey)).toMatchObject({
      id: 'doc-1',
      enabled: true,
      archived: false,
      display_status: 'available',
    })
  })

  it('keeps newer per-document optimistic state when an overlapping batch mutation fails', async () => {
    const { client, consoleQuery, fail, mutate } = await setup()
    const listKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
      input: { params: { dataset_id: datasetId }, query: { page: 1, limit: 10 } },
    })
    const doc1 = createDoc('doc-1', { enabled: true, display_status: 'available' })
    const doc2 = createDoc('doc-2', { enabled: true, display_status: 'available' })
    client.setQueryData(listKey, {
      data: [doc1, doc2],
      total: 2,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)

    const options =
      consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
    const batchVars = {
      params: { dataset_id: datasetId, action: 'disable' as const },
      query: { document_id: ['doc-1', 'doc-2'] },
    }
    const singleVars = {
      params: { dataset_id: datasetId, action: 'archive' as const },
      query: { document_id: ['doc-1'] },
    }

    const batchSnapshot = await mutate(options, batchVars)
    await mutate(options, singleVars)

    // When the earlier batch disable fails, doc-2 rolls back to available while doc-1 retains
    // the newer single archive state.
    await fail(options, new Error('Batch failed'), batchVars, batchSnapshot)

    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        { id: 'doc-1', enabled: false, archived: true, display_status: 'archived' },
        { id: 'doc-2', enabled: true, archived: false, display_status: 'available' },
      ],
    })
  })
})
