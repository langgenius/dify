import type {
  DocumentDetailResponse,
  DocumentWithSegmentsListResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { UrlUpdateEvent } from 'nuqs/adapters/testing'
import type { consoleClient } from '@/service/console'
import { zDocumentWithSegmentsListResponse } from '@dify/contracts/api/console/datasets/zod.gen'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { toast } from '@/app/notifications'
import DatasetDetailContext from '@/context/dataset-detail'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import Documents from '../index'

const navigation = createTestNavigation({
  url: '/datasets/dataset-1/documents',
  params: { datasetId: 'dataset-1' },
})
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const api = vi.hoisted(() => ({
  documents: vi.fn<typeof consoleClient.datasets.byDatasetId.documents.get>(),
  documentDetail: vi.fn<typeof consoleClient.datasets.byDatasetId.documents.byDocumentId.get>(),
  rename: vi.fn<typeof consoleClient.datasets.byDatasetId.documents.byDocumentId.rename.post>(),
  status: vi.fn<typeof consoleClient.datasets.byDatasetId.documents.status.byAction.batch.patch>(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.documents.get': api.documents,
      'datasets.byDatasetId.documents.byDocumentId.get': api.documentDetail,
      'datasets.byDatasetId.metadata.get': async () => ({
        doc_metadata: [],
        built_in_field_enabled: false,
      }),
      'datasets.metadata.builtIn.get': async () => ({ fields: [] }),
      'datasets.byDatasetId.autoDisableLogs.get': async () => ({ document_ids: [] }),
      'datasets.byDatasetId.errorDocs.get': async () => ({ data: [], total: 0 }),
      'datasets.byDatasetId.documents.byDocumentId.rename.post': api.rename,
      'datasets.byDatasetId.documents.status.byAction.batch.patch': api.status,
    }),
  }
})

const dataset = () =>
  createDatasetFixture({ permission_keys: ['dataset.acl.use', 'dataset.acl.edit'] })
const documentList = (overrides: Partial<DocumentWithSegmentsListResponse> = {}) =>
  zDocumentWithSegmentsListResponse.parse({
    data: ['Guide', 'Reference'].map((name, index) => ({
      id: `doc-${index}`,
      name,
      position: index + 1,
      data_source_type: 'upload_file',
      indexing_status: 'completed',
      enabled: true,
      archived: false,
      display_status: 'available',
      created_at: 1700000000,
      doc_form: 'text_model',
      data_source_detail_dict: {
        upload_file: {
          id: `file-${index}`,
          name: `${name}.pdf`,
          extension: 'pdf',
          mime_type: 'application/pdf',
          size: 1024,
          created_at: 1700000000,
          created_by: 'user-1',
        },
      },
    })),
    total: 2,
    page: 1,
    limit: 10,
    has_more: false,
    ...overrides,
  })
async function renderDocuments({
  searchParams = '',
  currentDataset = dataset(),
  cached,
}: {
  searchParams?: string
  currentDataset?: ReturnType<typeof dataset>
  cached?: ReturnType<typeof documentList>
} = {}) {
  const queryClient = createConsoleQueryClient()
  if (cached)
    queryClient.setQueryData(
      consoleQuery.datasets.byDatasetId.documents.get.queryKey({
        input: {
          params: { dataset_id: 'dataset-1' },
          query: { page: 1, limit: 10, keyword: '', sort: '-created_at' },
        },
      }),
      cached,
    )
  const onUrlUpdate = vi.fn<(event: UrlUpdateEvent) => void>()
  let rendered!: ReturnType<typeof renderWithConsoleQuery>
  await act(async () => {
    rendered = renderWithConsoleQuery(
      <NuqsTestingAdapter hasMemory searchParams={searchParams} onUrlUpdate={onUrlUpdate}>
        <DatasetDetailContext value={{ dataset: currentDataset }}>
          <Documents datasetId="dataset-1" />
        </DatasetDetailContext>
      </NuqsTestingAdapter>,
      { queryClient, accountProfile: { id: 'user-1' }, workspacePermissionKeys: [], features: {} },
    )
  })
  return { ...rendered, user: userEvent.setup(), queryClient, onUrlUpdate }
}

async function setup(options?: Parameters<typeof renderDocuments>[0]) {
  const result = await renderDocuments(options)
  await waitFor(() => expect(screen.queryByRole('progressbar')).not.toBeInTheDocument())
  return result
}
const filter = () =>
  screen.getByRole('combobox', { name: 'datasetDocuments.list.table.header.status' })
const search = () => screen.getByRole('searchbox')
const lastURL = (onUrlUpdate: Awaited<ReturnType<typeof setup>>['onUrlUpdate']) =>
  onUrlUpdate.mock.lastCall?.[0].searchParams

beforeEach(() => {
  api.documents.mockReset().mockResolvedValue(documentList())
  api.documentDetail.mockReset().mockResolvedValue({ id: 'doc-0', doc_metadata: [] })
  api.rename
    .mockReset()
    .mockImplementation(async ({ body }) => ({ ...documentList().data[1]!, name: body.name }))
  api.status.mockReset().mockResolvedValue({ result: 'success' })
  navigation.router.push.mockReset()
})
afterEach(() => vi.useRealTimers())

it('replaces initial loading with the real document rows', async () => {
  const request = createDeferred<ReturnType<typeof documentList>>()
  api.documents.mockReturnValue(request.promise)
  await renderDocuments()
  expect(screen.getByRole('progressbar')).toBeInTheDocument()
  expect(screen.queryByText('Guide')).not.toBeInTheDocument()
  await act(async () => request.resolve(documentList()))
  expect(await screen.findByText('Guide')).toBeInTheDocument()
  expect(screen.getByText('Reference')).toBeInTheDocument()
})

it('keeps cached rows visible until a background refresh returns the changed documents', async () => {
  const request = createDeferred<ReturnType<typeof documentList>>()
  const { queryClient } = await setup()
  api.documents.mockReturnValueOnce(request.promise)
  act(() => {
    void queryClient.invalidateQueries({
      queryKey: consoleQuery.datasets.byDatasetId.documents.get.key(),
    })
  })
  expect(screen.getByText('Guide')).toBeInTheDocument()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  await act(async () => request.resolve(documentList({ data: [documentList().data[1]!] })))
  await waitFor(() => expect(screen.queryByText('Guide')).not.toBeInTheDocument())
  expect(screen.getByText('Reference')).toBeInTheDocument()
})

it.each([
  ['upload_file', 'general', 'addFile', 'create'],
  ['notion_import', 'general', 'addPages', 'create'],
  ['website_crawl', 'general', 'addUrl', 'create'],
  ['upload_file', 'rag_pipeline', 'addFile', 'create-from-pipeline'],
] as const)(
  'opens the matching import flow for %s in %s mode',
  async (data_source_type, runtime_mode, action, route) => {
    const { user } = await setup({
      currentDataset: createDatasetFixture({ ...dataset(), data_source_type, runtime_mode }),
    })
    await user.click(screen.getByRole('button', { name: `datasetDocuments.list.${action}` }))
    expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith(
      `/datasets/dataset-1/documents/${route}`,
    )
  },
)

async function setupEmptyDocuments(overrides: Partial<ReturnType<typeof dataset>>) {
  api.documents.mockResolvedValue(documentList({ data: [], total: 0 }))
  return setup({
    currentDataset: createDatasetFixture({ ...dataset(), ...overrides }),
  })
}

it('shows the upload empty state and navigates to document creation from its action', async () => {
  const { user } = await setupEmptyDocuments({ data_source_type: 'upload_file' })
  expect(screen.getByText('datasetDocuments.list.empty.upload.tip')).toBeInTheDocument()
  await user.click(screen.getAllByRole('button', { name: 'datasetDocuments.list.addFile' }).at(-1)!)
  expect(navigation.router.push).toHaveBeenCalledWith('/datasets/dataset-1/documents/create')
})

it('waits for a search that follows an empty result instead of showing the empty state', async () => {
  const { user } = await setupEmptyDocuments({ data_source_type: 'upload_file' })
  let resolveSearch!: (value: ReturnType<typeof documentList>) => void
  api.documents.mockImplementation(async ({ query }) =>
    query?.keyword === 'Guide'
      ? new Promise((resolve) => {
          resolveSearch = resolve
        })
      : documentList({ data: [], total: 0 }),
  )
  await user.type(search(), 'Guide')
  await waitFor(() =>
    expect(api.documents).toHaveBeenLastCalledWith({
      params: { dataset_id: 'dataset-1' },
      query: expect.objectContaining({ keyword: 'Guide' }),
    }),
  )
  expect(screen.queryByText('datasetDocuments.list.empty.upload.tip')).not.toBeInTheDocument()
  expect(screen.getByRole('progressbar')).toBeInTheDocument()

  await act(async () => resolveSearch(documentList()))
  expect(await screen.findByRole('checkbox', { name: 'Guide' })).toBeInTheDocument()
})

it('shows the sync empty state for notion_import datasets', async () => {
  await setupEmptyDocuments({ data_source_type: 'notion_import' })
  expect(screen.getByText('datasetDocuments.list.empty.sync.tip')).toBeInTheDocument()
})

async function expectCreationAndMetadataWithheld(overrides: Partial<ReturnType<typeof dataset>>) {
  await setupEmptyDocuments(overrides)
  expect(
    screen.queryByRole('button', { name: 'datasetDocuments.list.addFile' }),
  ).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'dataset.metadata.metadata' }),
  ).not.toBeInTheDocument()
}

it('withholds document creation and metadata editing when edit permission is unavailable', async () => {
  await expectCreationAndMetadataWithheld({ permission_keys: [] })
})

it('withholds document creation and metadata editing and shows notice when embedding is unavailable', async () => {
  await expectCreationAndMetadataWithheld({ embedding_available: false })
  expect(screen.getByText('dataset.embeddingModelNotAvailable')).toBeInTheDocument()
})

it('restores bookmarked search, pagination, sorting and a legacy status filter in the service request', async () => {
  await setup({ searchParams: '?page=3&limit=25&keyword=initial&status=enabled&sort=hit_count' })
  expect(search()).toHaveValue('initial')
  expect(api.documents).toHaveBeenCalledWith({
    params: { dataset_id: 'dataset-1' },
    query: {
      page: 3,
      limit: 25,
      keyword: 'initial',
      status: 'available',
      sort: 'hit_count',
    },
  })
})

it('clears document selection and resets the bookmarked page when the search changes', async () => {
  const { user, onUrlUpdate } = await setup({ searchParams: '?page=3&keyword=initial' })
  await user.click(screen.getByRole('checkbox', { name: 'Guide' }))
  expect(screen.getByRole('button', { name: 'dataset.batchAction.cancel' })).toBeInTheDocument()
  await user.clear(search())
  await user.type(search(), 'Reference')
  await waitFor(() => expect(lastURL(onUrlUpdate)?.get('keyword')).toBe('Reference'))
  expect(lastURL(onUrlUpdate)?.get('page')).toBeNull()
  expect(screen.getByRole('checkbox', { name: 'Guide' })).not.toBeChecked()
  expect(
    screen.queryByRole('button', { name: 'dataset.batchAction.cancel' }),
  ).not.toBeInTheDocument()
  await waitFor(() =>
    expect(api.documents).toHaveBeenLastCalledWith({
      params: { dataset_id: 'dataset-1' },
      query: expect.objectContaining({ page: 1, keyword: 'Reference' }),
    }),
  )
})

it('selects document rows and clears selection when the status filter changes', async () => {
  const { user, onUrlUpdate } = await setup({ searchParams: '?page=3&status=error' })
  await user.click(screen.getByRole('checkbox', { name: 'common.operation.selectAll' }))
  expect(screen.getByRole('checkbox', { name: 'Guide' })).toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Reference' })).toBeChecked()
  await user.click(screen.getByRole('button', { name: 'dataset.batchAction.cancel' }))
  expect(screen.getByRole('checkbox', { name: 'Guide' })).not.toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'Reference' })).not.toBeChecked()
  await user.click(screen.getByRole('checkbox', { name: 'common.operation.selectAll' }))
  await user.click(filter())
  await user.click(
    await screen.findByRole('option', { name: 'datasetDocuments.list.status.available' }),
  )
  await waitFor(() => expect(lastURL(onUrlUpdate)?.get('status')).toBe('available'))
  expect(lastURL(onUrlUpdate)?.get('page')).toBeNull()
  expect(screen.getByRole('checkbox', { name: 'Guide' })).not.toBeChecked()
  expect(filter()).toHaveTextContent('datasetDocuments.list.status.available')
  await user.click(filter())
  await user.click(await screen.findByRole('option', { name: 'datasetDocuments.list.index.all' }))
  await waitFor(() => expect(lastURL(onUrlUpdate)?.get('status')).toBeNull())
})

it('requests the next page and resets the page when changing the page size or sort', async () => {
  api.documents.mockResolvedValue(documentList({ total: 100, has_more: true }))
  const { user, onUrlUpdate } = await setup()
  await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))
  await waitFor(() => expect(lastURL(onUrlUpdate)?.get('page')).toBe('2'))
  await user.click(
    within(screen.getByRole('radiogroup', { name: 'common.pagination.perPage' })).getByRole(
      'radio',
      { name: '25' },
    ),
  )
  await waitFor(() => expect(lastURL(onUrlUpdate)?.get('limit')).toBe('25'))
  expect(lastURL(onUrlUpdate)?.get('page')).toBeNull()
  await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))
  await user.click(
    screen.getByRole('button', { name: 'datasetDocuments.list.table.header.hitCount' }),
  )
  await waitFor(() => expect(lastURL(onUrlUpdate)?.get('sort')).toBe('-hit_count'))
  expect(lastURL(onUrlUpdate)?.get('page')).toBeNull()
  expect(
    screen.getByRole('columnheader', { name: 'datasetDocuments.list.table.header.hitCount' }),
  ).toHaveAttribute('aria-sort', 'descending')
  await user.click(
    screen.getByRole('button', { name: 'datasetDocuments.list.table.header.hitCount' }),
  )
  await waitFor(() => expect(lastURL(onUrlUpdate)?.get('sort')).toBe('hit_count'))
  expect(
    screen.getByRole('columnheader', { name: 'datasetDocuments.list.table.header.hitCount' }),
  ).toHaveAttribute('aria-sort', 'ascending')
  expect(api.documents).toHaveBeenLastCalledWith({
    params: { dataset_id: 'dataset-1' },
    query: expect.objectContaining({ page: 1, limit: 25, sort: 'hit_count' }),
  })
})

it('renames the selected document through its real form and refreshes its cached list and detail', async () => {
  const { user, queryClient } = await setup()
  const detailKey = (id: string) =>
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.get.queryKey({
      input: {
        params: { dataset_id: 'dataset-1', document_id: id },
        query: { metadata: 'without' },
      },
    })
  queryClient.setQueryData(detailKey('doc-0'), documentList().data[0])
  queryClient.setQueryData(detailKey('doc-1'), documentList().data[1])
  const row = screen.getByRole('row', { name: /Reference/ })
  await user.click(within(row).getByRole('button', { name: 'datasetDocuments.list.table.rename' }))
  const dialog = await screen.findByRole('dialog', { name: 'datasetDocuments.list.table.rename' })
  const input = within(dialog).getByRole('textbox', { name: 'datasetDocuments.list.table.name' })
  expect(input).toHaveValue('Reference')
  await user.clear(input)
  await user.type(input, 'API Reference')
  api.documents.mockResolvedValue(
    documentList({
      data: documentList().data.map((doc) =>
        doc.id === 'doc-1' ? { ...doc, name: 'API Reference' } : doc,
      ),
    }),
  )
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
  expect(api.rename).toHaveBeenCalledExactlyOnceWith({
    params: { dataset_id: 'dataset-1', document_id: 'doc-1' },
    body: { name: 'API Reference' },
  })
  expect(await screen.findByText('API Reference')).toBeInTheDocument()
  expect(queryClient.getQueryState(detailKey('doc-1'))?.isInvalidated).toBe(true)
  expect(queryClient.getQueryState(detailKey('doc-0'))?.isInvalidated).toBe(false)
})

it('polls processing documents until all documents reach a terminal state', async () => {
  vi.useFakeTimers()
  const pending = documentList({
    data: documentList().data.map((doc) => ({
      ...doc,
      indexing_status: 'indexing',
      display_status: 'indexing',
    })),
  })
  api.documents.mockResolvedValue(documentList())
  await renderDocuments({ cached: pending })
  expect(api.documents).not.toHaveBeenCalled()
  await act(async () => vi.advanceTimersByTimeAsync(2500))
  expect(api.documents).toHaveBeenCalledOnce()
  await act(async () => vi.advanceTimersByTimeAsync(10000))
  expect(api.documents).toHaveBeenCalledOnce()
  expect(screen.getByText('Guide')).toBeInTheDocument()
})

it('continues polling an empty indexing filter so newly queued documents can appear', async () => {
  vi.useFakeTimers()
  api.documents.mockResolvedValue(documentList({ data: [], total: 0 }))
  await renderDocuments({ searchParams: '?status=indexing' })
  await act(async () => vi.advanceTimersByTimeAsync(5000))
  expect(api.documents).toHaveBeenCalledTimes(3)
  expect(api.documents).toHaveBeenLastCalledWith({
    params: { dataset_id: 'dataset-1' },
    query: expect.objectContaining({ status: 'indexing' }),
  })
})

it('opens real metadata management and returns to the document list', async () => {
  const { user } = await setup()
  await user.click(screen.getByRole('button', { name: 'dataset.metadata.metadata' }))
  const dialog = await screen.findByRole('dialog', { name: 'dataset.metadata.metadata' })
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
  expect(screen.getByText('Guide')).toBeInTheDocument()
})

it('keeps page 1 documents visible with aria-busy while page 2 is pending', async () => {
  const page1 = documentList({ total: 20, has_more: true })
  const page2Deferred = createDeferred<ReturnType<typeof documentList>>()
  api.documents.mockImplementation(async ({ query }) => {
    if (query?.page === 2) return page2Deferred.promise
    return page1
  })

  const { user } = await setup()
  expect(screen.getByText('Guide')).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Go to page 2' }))
  await waitFor(() =>
    expect(api.documents).toHaveBeenCalledWith(
      expect.objectContaining({ query: expect.objectContaining({ page: 2 }) }),
    ),
  )

  expect(screen.getByText('Guide')).toBeInTheDocument()
  expect(screen.getByText('Reference')).toBeInTheDocument()
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  const tbody = screen.getByRole('table').querySelector('tbody')
  expect(tbody).toHaveAttribute('aria-busy', 'true')
  expect(tbody).toHaveClass('opacity-60')

  await act(async () => {
    page2Deferred.resolve(
      documentList({
        page: 2,
        total: 20,
        data: [
          {
            ...page1.data[0]!,
            id: 'doc-page-2',
            name: 'Page Two Guide',
          },
        ],
      }),
    )
  })

  expect(await screen.findByText('Page Two Guide')).toBeInTheDocument()
  expect(screen.queryByText('Guide')).not.toBeInTheDocument()
  expect(screen.getByRole('table').querySelector('tbody')).not.toHaveAttribute('aria-busy')
})

it('does not retain previous dataset documents when datasetId changes', async () => {
  const { rerender, queryClient, onUrlUpdate } = await setup()
  expect(screen.getByText('Guide')).toBeInTheDocument()

  const dataset2Deferred = createDeferred<ReturnType<typeof documentList>>()
  api.documents.mockReturnValue(dataset2Deferred.promise)

  await act(async () => {
    rerender(
      <NuqsTestingAdapter hasMemory searchParams="" onUrlUpdate={onUrlUpdate}>
        <DatasetDetailContext value={{ dataset: createDatasetFixture({ id: 'dataset-2' }) }}>
          <Documents datasetId="dataset-2" />
        </DatasetDetailContext>
      </NuqsTestingAdapter>,
    )
  })
  expect(
    queryClient.getQueryData(
      consoleQuery.datasets.byDatasetId.documents.get.queryKey({
        input: {
          params: { dataset_id: 'dataset-2' },
          query: { page: 1, limit: 10, keyword: '', sort: '-created_at' },
        },
      }),
    ),
  ).toBeUndefined()

  await waitFor(() => expect(screen.queryByText('Guide')).not.toBeInTheDocument())
  expect(screen.getByRole('progressbar')).toBeInTheDocument()
})

it('optimistically toggles document enable switch across row status and rolls back on failure', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const initial = documentList({
      data: documentList().data.map((doc, idx) =>
        idx === 0 ? { ...doc, enabled: false, display_status: 'disabled' } : doc,
      ),
    })
    api.documents.mockResolvedValue(initial)
    const pendingStatus = createDeferred<{ result: 'success' }>()
    api.status.mockReturnValueOnce(pendingStatus.promise)

    const { user } = await setup()
    const guideRow = screen.getByText('Guide').closest('tr')!
    const toggle = within(guideRow).getByRole('switch')
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    expect(within(guideRow).getByText('datasetDocuments.list.status.disabled')).toBeInTheDocument()

    await user.click(toggle)

    await waitFor(() => {
      expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
      expect(
        within(guideRow).getByText('datasetDocuments.list.status.available'),
      ).toBeInTheDocument()
    })
    expect(api.status).toHaveBeenCalledWith({
      params: { dataset_id: 'dataset-1', action: 'enable' },
      query: { document_id: ['doc-0'] },
    })

    await act(async () => {
      pendingStatus.reject(new Error('Enable failed'))
    })

    await waitFor(() => expect(errorToast).toHaveBeenCalledWith('Enable failed'))
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'false')
    expect(within(guideRow).getByText('datasetDocuments.list.status.disabled')).toBeInTheDocument()
  } finally {
    errorToast.mockRestore()
  }
})

it('optimistically archives and unarchives a row across status badge and switch and rolls back on error', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const pendingArchive = createDeferred<{ result: 'success' }>()
    api.status.mockReturnValueOnce(pendingArchive.promise)

    const { user } = await setup()
    const guideRow = screen.getByText('Guide').closest('tr')!
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
    expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()

    await user.click(within(guideRow).getByRole('button', { name: 'common.operation.more' }))
    await user.click(
      await screen.findByRole('menuitem', { name: 'datasetDocuments.list.action.archive' }),
    )

    await waitFor(() => {
      expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-disabled', 'true')
      expect(
        within(guideRow).getByText('datasetDocuments.list.status.archived'),
      ).toBeInTheDocument()
    })

    await act(async () => {
      pendingArchive.reject(new Error('Archive failed'))
    })

    await waitFor(() => expect(errorToast).toHaveBeenCalledWith('Archive failed'))
    expect(within(guideRow).getByRole('switch')).not.toHaveAttribute('aria-disabled', 'true')
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
    expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
  } finally {
    errorToast.mockRestore()
  }
})

it('optimistically updates all selected rows during batch disable and rolls back all on rejection', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const pendingBatch = createDeferred<{ result: 'success' }>()
    api.status.mockReturnValueOnce(pendingBatch.promise)

    const { user } = await setup()
    const guideRow = screen.getByText('Guide').closest('tr')!
    const refRow = screen.getByText('Reference').closest('tr')!

    await user.click(screen.getByRole('checkbox', { name: 'common.operation.selectAll' }))
    await user.click(screen.getByRole('button', { name: 'dataset.batchAction.disable' }))

    await waitFor(() => {
      expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'false')
      expect(within(refRow).getByRole('switch')).toHaveAttribute('aria-checked', 'false')
      expect(
        within(guideRow).getByText('datasetDocuments.list.status.disabled'),
      ).toBeInTheDocument()
      expect(within(refRow).getByText('datasetDocuments.list.status.disabled')).toBeInTheDocument()
    })
    expect(api.status).toHaveBeenCalledWith({
      params: { dataset_id: 'dataset-1', action: 'disable' },
      query: { document_id: ['doc-0', 'doc-1'] },
    })

    await act(async () => {
      pendingBatch.reject(new Error('Batch disable failed'))
    })

    await waitFor(() => expect(errorToast).toHaveBeenCalledWith('Batch disable failed'))
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
    expect(within(refRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
    expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
    expect(within(refRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
  } finally {
    errorToast.mockRestore()
  }
})

it('restores committed enabled state when batch disable and overlapping row enable both fail', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const pendingBatch = createDeferred<{ result: 'success' }>()
    const pendingRow = createDeferred<{ result: 'success' }>()
    api.status.mockReturnValueOnce(pendingBatch.promise).mockReturnValueOnce(pendingRow.promise)

    const { user } = await setup()
    const guideRow = screen.getByText('Guide').closest('tr')!
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')

    await user.click(screen.getByRole('checkbox', { name: 'Guide' }))
    await user.click(screen.getByRole('button', { name: 'dataset.batchAction.disable' }))

    await waitFor(() => {
      expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'false')
      expect(
        within(guideRow).getByText('datasetDocuments.list.status.disabled'),
      ).toBeInTheDocument()
    })

    await user.click(within(guideRow).getByRole('switch'))
    await waitFor(() => {
      expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
      expect(
        within(guideRow).getByText('datasetDocuments.list.status.available'),
      ).toBeInTheDocument()
    })

    await act(async () => {
      pendingBatch.reject(new Error('Batch failed'))
    })
    await act(async () => {
      pendingRow.reject(new Error('Row failed'))
    })

    await waitFor(() => expect(errorToast).toHaveBeenCalledWith('Row failed'))
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
    expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
  } finally {
    errorToast.mockRestore()
  }
})

it('lets a newer batch enable supersede a still-pending row disable on both row switch and status', async () => {
  const pendingRowDisable = createDeferred<{ result: 'success' }>()
  const pendingBatchEnable = createDeferred<{ result: 'success' }>()
  api.status
    .mockReturnValueOnce(pendingRowDisable.promise)
    .mockReturnValueOnce(pendingBatchEnable.promise)

  const { user } = await setup()
  const guideRow = screen.getByText('Guide').closest('tr')!
  expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
  expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()

  await user.click(within(guideRow).getByRole('switch'))
  await waitFor(() => {
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'false')
    expect(within(guideRow).getByText('datasetDocuments.list.status.disabled')).toBeInTheDocument()
  })

  await user.click(screen.getByRole('checkbox', { name: 'Guide' }))
  await user.click(screen.getByRole('button', { name: 'dataset.batchAction.enable' }))

  await waitFor(() => {
    expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
    expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
  })

  await act(async () => {
    pendingBatchEnable.resolve({ result: 'success' })
  })
  expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
  expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()

  await act(async () => {
    pendingRowDisable.resolve({ result: 'success' })
  })
  expect(within(guideRow).getByRole('switch')).toHaveAttribute('aria-checked', 'true')
  expect(within(guideRow).getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
})

it('cancels pending cross-page metadata loading when clearing selection from the batch bar', async () => {
  const page1 = documentList({ total: 20, has_more: true })
  const page2 = documentList({
    page: 2,
    total: 20,
    data: [
      {
        ...page1.data[0]!,
        id: 'doc-page-2',
        name: 'Page Two Guide',
      },
    ],
  })
  api.documents.mockImplementation(async ({ query }) => (query?.page === 2 ? page2 : page1))
  const pendingDetail = createDeferred<DocumentDetailResponse>()
  api.documentDetail.mockReturnValueOnce(pendingDetail.promise)

  const { user } = await setup()
  await user.click(screen.getByRole('checkbox', { name: 'Guide' }))
  await user.click(screen.getByRole('button', { name: 'Go to page 2' }))
  expect(await screen.findByText('Page Two Guide')).toBeInTheDocument()

  const batchBar = screen.getByRole('button', { name: 'dataset.batchAction.cancel' }).parentElement!
  const editMetadataButton = within(batchBar).getByRole('button', {
    name: 'dataset.metadata.metadata',
  })
  await user.click(editMetadataButton)

  await waitFor(() =>
    expect(api.documentDetail).toHaveBeenCalledExactlyOnceWith({
      params: { dataset_id: 'dataset-1', document_id: 'doc-0' },
      query: { metadata: 'only' },
    }),
  )
  expect(editMetadataButton).toBeDisabled()

  await user.click(within(batchBar).getByRole('button', { name: 'dataset.batchAction.cancel' }))
  expect(
    screen.queryByRole('button', { name: 'dataset.batchAction.cancel' }),
  ).not.toBeInTheDocument()

  await act(async () => {
    pendingDetail.resolve({ id: 'doc-0', doc_metadata: [] })
  })
  expect(
    screen.queryByRole('dialog', { name: 'dataset.metadata.batchEditMetadata.editMetadata' }),
  ).not.toBeInTheDocument()
})
