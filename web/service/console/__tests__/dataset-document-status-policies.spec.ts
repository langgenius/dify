import type { MutationFunctionContext, QueryKey } from '@tanstack/react-query'
import { QueryClient, QueryObserver } from '@tanstack/react-query'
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
  const invalidateQueries = vi.spyOn(client, 'invalidateQueries')
  const invalidatedKeys = () =>
    invalidateQueries.mock.calls.map(([filters]) => filters?.queryKey as QueryKey)
  const context: MutationFunctionContext = { client, meta: undefined }
  const mutate = (options: { onMutate?: unknown }, variables: unknown) =>
    (options.onMutate as MutationCallback)(variables, context)
  const fail = (
    options: { onError?: unknown },
    error: unknown,
    variables: unknown,
    snapshot: unknown,
  ) => (options.onError as MutationCallback)(error, variables, snapshot, context)
  const success = (
    options: { onSuccess?: unknown },
    data: unknown,
    variables: unknown,
    snapshot: unknown,
  ) => (options.onSuccess as MutationCallback)(data, variables, snapshot, context)
  return {
    client,
    consoleQuery,
    fail,
    invalidatedKeys,
    mutate,
    success,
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
    client.setQueryData(detailKey, doc1)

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

    // When the earlier batch disable fails, doc-2 rolls back to available while doc-1 drops the
    // failed disable (enabled stays true) and retains the newer pending archive state.
    await fail(options, new Error('Batch failed'), batchVars, batchSnapshot)

    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        { id: 'doc-1', enabled: true, archived: true, display_status: 'archived' },
        { id: 'doc-2', enabled: true, archived: false, display_status: 'available' },
      ],
    })
  })

  async function setupBatchDisableAndRowEnable() {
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
    const doc1 = createDoc('doc-1', { enabled: true, display_status: 'available' })
    const doc2 = createDoc('doc-2', { enabled: true, display_status: 'available' })
    client.setQueryData(listKey, {
      data: [doc1, doc2],
      total: 2,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)
    client.setQueryData(detailKey, doc1)

    const options =
      consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
    const batchDisableVars = {
      params: { dataset_id: datasetId, action: 'disable' as const },
      query: { document_id: ['doc-1', 'doc-2'] },
    }
    const rowEnableVars = {
      params: { dataset_id: datasetId, action: 'enable' as const },
      query: { document_id: ['doc-1'] },
    }

    const batchSnapshot = await mutate(options, batchDisableVars)
    const rowSnapshot = await mutate(options, rowEnableVars)

    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        { id: 'doc-1', enabled: true, display_status: 'available' },
        { id: 'doc-2', enabled: false, display_status: 'disabled' },
      ],
    })

    function expectBaselineRestored() {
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
    }

    return {
      client,
      fail,
      listKey,
      options,
      batchDisableVars,
      rowEnableVars,
      batchSnapshot,
      rowSnapshot,
      expectBaselineRestored,
    }
  }

  it('restores committed enabled baseline when batch-disable and overlapping row-enable both fail (batch-first)', async () => {
    const {
      client,
      fail,
      listKey,
      options,
      batchDisableVars,
      rowEnableVars,
      batchSnapshot,
      rowSnapshot,
      expectBaselineRestored,
    } = await setupBatchDisableAndRowEnable()

    await fail(options, new Error('Batch disable failed'), batchDisableVars, batchSnapshot)
    // Row enable is still pending, so doc-1 stays enabled while doc-2 restores.
    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        { id: 'doc-1', enabled: true, display_status: 'available' },
        { id: 'doc-2', enabled: true, display_status: 'available' },
      ],
    })
    await fail(options, new Error('Row enable failed'), rowEnableVars, rowSnapshot)

    expectBaselineRestored()
  })

  it('restores committed enabled baseline when batch-disable and overlapping row-enable both fail (row-first)', async () => {
    const {
      client,
      fail,
      listKey,
      options,
      batchDisableVars,
      rowEnableVars,
      batchSnapshot,
      rowSnapshot,
      expectBaselineRestored,
    } = await setupBatchDisableAndRowEnable()

    await fail(options, new Error('Row enable failed'), rowEnableVars, rowSnapshot)
    // Batch disable is still pending, so doc-1 reflects the pending disable until batch settles.
    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        { id: 'doc-1', enabled: false, display_status: 'disabled' },
        { id: 'doc-2', enabled: false, display_status: 'disabled' },
      ],
    })
    await fail(options, new Error('Batch disable failed'), batchDisableVars, batchSnapshot)

    expectBaselineRestored()
  })

  it('restores to disabled when batch-disable succeeds and overlapping row-enable fails', async () => {
    const { client, consoleQuery, fail, mutate, success } = await setup()
    const listKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
      input: { params: { dataset_id: datasetId }, query: { page: 1, limit: 10 } },
    })
    client.setQueryData(listKey, {
      data: [createDoc('doc-1', { enabled: true, display_status: 'available' })],
      total: 1,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)

    const options =
      consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
    const batchDisableVars = {
      params: { dataset_id: datasetId, action: 'disable' as const },
      query: { document_id: ['doc-1'] },
    }
    const rowEnableVars = {
      params: { dataset_id: datasetId, action: 'enable' as const },
      query: { document_id: ['doc-1'] },
    }

    const batchSnapshot = await mutate(options, batchDisableVars)
    const rowSnapshot = await mutate(options, rowEnableVars)

    await success(options, { result: 'success' }, batchDisableVars, batchSnapshot)
    expect(client.getQueryData(listKey)).toMatchObject({
      data: [{ id: 'doc-1', enabled: true, display_status: 'available' }],
    })

    await fail(options, new Error('Row enable failed'), rowEnableVars, rowSnapshot)
    expect(client.getQueryData(listKey)).toMatchObject({
      data: [{ id: 'doc-1', enabled: false, display_status: 'disabled' }],
    })
  })

  it.each([
    { nextIndexingStatus: 'completed', expectedDisplayStatus: 'available' },
    { nextIndexingStatus: 'error', expectedDisplayStatus: 'error' },
  ])(
    'preserves polling progress ($nextIndexingStatus) instead of regressing display_status to indexing when archive fails',
    async ({ nextIndexingStatus, expectedDisplayStatus }) => {
      const { client, consoleQuery, fail, mutate } = await setup()
      const listKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
        input: { params: { dataset_id: datasetId }, query: { page: 1, limit: 10 } },
      })
      client.setQueryData(listKey, {
        data: [
          createDoc('doc-1', {
            enabled: true,
            archived: false,
            indexing_status: 'indexing',
            display_status: 'indexing',
          }),
        ],
        total: 1,
        page: 1,
        limit: 10,
        has_more: false,
      } as never)

      const options =
        consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
      const archiveVars = {
        params: { dataset_id: datasetId, action: 'archive' as const },
        query: { document_id: ['doc-1'] },
      }

      const snapshot = await mutate(options, archiveVars)
      expect(client.getQueryData(listKey)).toMatchObject({
        data: [
          {
            id: 'doc-1',
            enabled: true,
            archived: true,
            indexing_status: 'indexing',
            display_status: 'indexing',
          },
        ],
      })

      // Simulate polling updating the cached document while archive is still in flight.
      client.setQueryData(listKey, {
        data: [
          createDoc('doc-1', {
            enabled: true,
            archived: false,
            indexing_status: nextIndexingStatus,
            display_status: expectedDisplayStatus,
          }),
        ],
        total: 1,
        page: 1,
        limit: 10,
        has_more: false,
      } as never)

      await fail(options, new Error('Archive failed'), archiveVars, snapshot)

      expect(client.getQueryData(listKey)).toMatchObject({
        data: [
          {
            id: 'doc-1',
            enabled: true,
            archived: false,
            indexing_status: nextIndexingStatus,
            display_status: expectedDisplayStatus,
          },
        ],
      })
    },
  )

  it('preserves refreshed enabled state and display_status when a pending archive fails', async () => {
    const { client, consoleQuery, fail, invalidatedKeys, mutate } = await setup()
    const listKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
      input: { params: { dataset_id: datasetId }, query: { page: 1, limit: 10 } },
    })
    client.setQueryData(listKey, {
      data: [createDoc('doc-1', { enabled: true, archived: false, display_status: 'available' })],
      total: 1,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)

    const options =
      consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
    const archiveVars = {
      params: { dataset_id: datasetId, action: 'archive' as const },
      query: { document_id: ['doc-1'] },
    }

    const snapshot = await mutate(options, archiveVars)
    expect(client.getQueryData(listKey)).toMatchObject({
      data: [{ id: 'doc-1', enabled: true, archived: true, display_status: 'archived' }],
    })

    // Simulate a refetch completing while archive is pending after another session disables the doc.
    client.setQueryData(listKey, {
      data: [createDoc('doc-1', { enabled: false, archived: false, display_status: 'disabled' })],
      total: 1,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)

    await fail(options, new Error('Archive failed'), archiveVars, snapshot)

    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        {
          id: 'doc-1',
          enabled: false,
          archived: false,
          indexing_status: 'completed',
          display_status: 'disabled',
        },
      ],
    })
    expect(invalidatedKeys()).toEqual([])
  })

  it('derives disabled display_status from committed enable state and invalidates lagging sibling caches after indexing completes mid-rollback', async () => {
    const { client, consoleQuery, fail, mutate, success } = await setup()
    const listKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
      input: { params: { dataset_id: datasetId }, query: { page: 1, limit: 10 } },
    })
    const detailKey = consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.queryKey({
      input: {
        params: { dataset_id: datasetId, document_id: 'doc-1' },
        query: { metadata: 'without' },
      },
    })
    const initialDoc = createDoc('doc-1', {
      enabled: true,
      archived: false,
      indexing_status: 'indexing',
      display_status: 'indexing',
    })
    client.setQueryData(listKey, {
      data: [initialDoc],
      total: 1,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)
    client.setQueryData(detailKey, initialDoc)

    const options =
      consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
    const disableVars = {
      params: { dataset_id: datasetId, action: 'disable' as const },
      query: { document_id: ['doc-1'] },
    }
    const archiveVars = {
      params: { dataset_id: datasetId, action: 'archive' as const },
      query: { document_id: ['doc-1'] },
    }

    const disableSnapshot = await mutate(options, disableVars)
    const archiveSnapshot = await mutate(options, archiveVars)

    // Polling advances only the active list cache while detail cache stays at indexing.
    client.setQueryData(listKey, {
      data: [
        createDoc('doc-1', {
          enabled: true,
          archived: false,
          indexing_status: 'completed',
          display_status: 'available',
        }),
      ],
      total: 1,
      page: 1,
      limit: 10,
      has_more: false,
    } as never)

    await success(options, { result: 'success' }, disableVars, disableSnapshot)
    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        {
          id: 'doc-1',
          enabled: false,
          archived: true,
          indexing_status: 'completed',
          display_status: 'archived',
        },
      ],
    })
    expect(client.getQueryState(detailKey)?.isInvalidated).toBe(false)

    await fail(options, new Error('Archive failed'), archiveVars, archiveSnapshot)

    expect(client.getQueryData(listKey)).toMatchObject({
      data: [
        {
          id: 'doc-1',
          enabled: false,
          archived: false,
          indexing_status: 'completed',
          display_status: 'disabled',
        },
      ],
    })
    expect(client.getQueryState(listKey)?.isInvalidated).toBe(false)
    expect(client.getQueryState(detailKey)?.isInvalidated).toBe(true)
  })

  it('restarts an interrupted populated document-list refresh when status mutations fail', async () => {
    const { client, consoleQuery, fail, invalidatedKeys, mutate } = await setup()
    const listKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
      input: { params: { dataset_id: datasetId }, query: { page: 1, limit: 10 } },
    })
    const doc1 = createDoc('doc-1', { enabled: true, display_status: 'available' })
    const remoteAdded = createDoc('doc-remote', { enabled: true, display_status: 'available' })
    const initialPage = {
      data: [doc1],
      total: 1,
      page: 1,
      limit: 10,
      has_more: false,
    }
    const restartedPage = {
      data: [doc1, remoteAdded],
      total: 2,
      page: 1,
      limit: 10,
      has_more: false,
    }
    client.setQueryData(listKey, initialPage as never)

    const interruptedRefresh = createDeferred<typeof initialPage>()
    const fetchDocuments = vi
      .fn()
      .mockReturnValueOnce(interruptedRefresh.promise)
      .mockResolvedValueOnce(restartedPage)

    const observer = new QueryObserver(client, {
      queryKey: listKey,
      queryFn: fetchDocuments,
      staleTime: 0,
    })
    const unsubscribe = observer.subscribe(() => undefined)
    try {
      await vi.waitFor(() => expect(fetchDocuments).toHaveBeenCalledTimes(1))

      const options =
        consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions()
      const variables = {
        params: { dataset_id: datasetId, action: 'disable' as const },
        query: { document_id: ['doc-1'] },
      }
      const snapshot = await mutate(options, variables)
      interruptedRefresh.resolve(initialPage)

      await fail(options, new Error('Disable failed'), variables, snapshot)

      expect(invalidatedKeys()).toEqual([listKey])
      await vi.waitFor(() => expect(fetchDocuments).toHaveBeenCalledTimes(2))
      await vi.waitFor(() => expect(client.getQueryData(listKey)).toEqual(restartedPage))
    } finally {
      unsubscribe()
      observer.destroy()
    }
  })
})
