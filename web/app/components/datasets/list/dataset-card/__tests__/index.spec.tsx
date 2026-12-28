import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { consoleClient } from '@/service/console'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { getDefaultDocumentListQuery } from '@/app/components/datasets/documents/status-filter'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { PREFETCH_INTENT_DELAY_MS } from '@/hooks/use-prefetch-on-intent'
import { consoleQuery } from '@/service/console'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetCard from '../index'

const testNavigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  testNavigation,
)

const api = vi.hoisted(() => ({
  bindTags: vi.fn<typeof consoleClient.tagBindings.post>(),
  datasetDetail: vi.fn<typeof consoleClient.datasets.byDatasetId.get>(),
  documents: vi.fn<typeof consoleClient.datasets.byDatasetId.documents.get>(),
  queries: vi.fn<typeof consoleClient.datasets.byDatasetId.queries.get>(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'tags.get': async () => [{ id: 'tag-1', name: 'Research', type: 'knowledge' }],
      'datasets.byDatasetId.get': (input) => api.datasetDetail(input),
      'datasets.byDatasetId.documents.get': (input) => api.documents(input),
      'datasets.byDatasetId.queries.get': (input) => api.queries(input),
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'tagBindings.post': api.bindTags,
    }),
  }
})

beforeEach(() => {
  testNavigation.router.push.mockReset()
  api.bindTags.mockReset().mockResolvedValue({ result: 'success' })
  api.datasetDetail
    .mockReset()
    .mockImplementation(async ({ params }) =>
      createDatasetFixture({ id: params.dataset_id, runtime_mode: 'general' }),
    )
  api.documents.mockReset().mockResolvedValue({
    data: [],
    total: 0,
    page: 1,
    limit: 10,
    has_more: false,
  })
  api.queries.mockReset().mockResolvedValue({
    data: [],
    total: 0,
    page: 1,
    limit: 10,
    has_more: false,
  })
})
afterEach(() => act(() => toast.dismiss()))

function setup(
  overrides: Partial<DatasetDetailWithPartialMembersResponse> = {},
  workspacePermissionKeys: string[] = [],
) {
  const dataset = createDatasetFixture(overrides)
  const onSuccess = vi.fn()
  const rendered = renderWithConsoleQuery(
    <>
      <AppToaster />
      <DatasetCard onDelete={vi.fn()} dataset={dataset} onSuccess={onSuccess} />
    </>,
    {
      accountProfile: { id: 'user-1' },
      workspacePermissionKeys,
      systemFeatures: { rbac_enabled: true },
    },
  )
  return { ...rendered, user: userEvent.setup(), dataset, onSuccess }
}

it('exposes the document entry as a named link reachable by keyboard', async () => {
  const { user, dataset } = setup()
  const link = screen.getByRole('link', { name: dataset.name })
  expect(link).toHaveAttribute('href', `/datasets/${TEST_DATASET_ID}/documents`)
  await user.tab()
  expect(link).toHaveFocus()
})

it.each([true, null, undefined])(
  'keeps the card available and describes the entry with its description for reranking state %s',
  (reranking) => {
    setup({ embedding_available: true, reranking_available: reranking })
    expect(screen.getByRole('link', { name: 'Test Dataset' })).toHaveAccessibleDescription(
      'Test description',
    )
  },
)

it.each([
  { embedding_available: false, reranking_available: true },
  { embedding_available: true, reranking_available: false },
])('describes the entry as unavailable first for %o', (availability) => {
  setup(availability)
  expect(screen.getByRole('link', { name: 'Test Dataset' })).toHaveAccessibleDescription(
    'dataset.cornerLabel.unavailable Test description',
  )
})

it.each([
  {
    label: 'external recall',
    dataset: { provider: 'external', permission_keys: [DatasetACLPermission.RetrievalRecall] },
    destination: 'hitTesting',
  },
  {
    label: 'external settings',
    dataset: { provider: 'external', permission_keys: [] },
    destination: 'settings',
  },
  {
    label: 'unpublished pipeline',
    dataset: { runtime_mode: 'rag_pipeline', is_published: false },
    destination: 'pipeline',
  },
] satisfies {
  label: string
  dataset: Partial<DatasetDetailWithPartialMembersResponse>
  destination: string
}[])('links to $label for the corresponding dataset', ({ dataset, destination }) => {
  setup(dataset)
  expect(screen.getByRole('link', { name: 'Test Dataset' })).toHaveAttribute(
    'href',
    `/datasets/${TEST_DATASET_ID}/${destination}`,
  )
})

it('explains preview-only access while keeping tags visible and editing unavailable', async () => {
  const { user } = setup({
    name: 'Preview Only Dataset',
    permission_keys: [DatasetACLPermission.Preview],
    tags: [{ id: 'tag-1', name: 'Research', type: 'knowledge' }],
  })
  expect(screen.queryByRole('link', { name: 'Preview Only Dataset' })).not.toBeInTheDocument()
  expect(await screen.findByRole('combobox', { name: /^Research/ })).toBeDisabled()
  expect(
    screen.queryByRole('button', { name: /common\.operation\.moreActionsFor/ }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Preview Only Dataset' }))
  expect(await screen.findByText('app.noAccessResourcePermission')).toBeInTheDocument()
  expect(testNavigation.router.push).not.toHaveBeenCalled()
})

it.each([
  { label: 'dataset edit ACL', permissionKeys: [DatasetACLPermission.Edit], workspaceKeys: [] },
  {
    label: 'workspace tag management',
    permissionKeys: [DatasetACLPermission.Readonly],
    workspaceKeys: ['dataset.tag.manage'],
  },
])(
  'binds tags using $label without navigating to the dataset',
  async ({ permissionKeys, workspaceKeys }) => {
    const { user, onSuccess } = setup({ permission_keys: permissionKeys }, workspaceKeys)
    const trigger = screen.getByRole('combobox', { name: /^common\.tag\.addTag/ })
    await user.click(trigger)
    await user.click(await screen.findByRole('option', { name: 'Research' }))
    await user.click(trigger)
    await waitFor(() =>
      expect(api.bindTags).toHaveBeenCalledExactlyOnceWith({
        body: { tag_ids: ['tag-1'], target_id: TEST_DATASET_ID, type: 'knowledge' },
      }),
    )
    await waitFor(() => expect(onSuccess).toHaveBeenCalledOnce())
    expect(testNavigation.router.push).not.toHaveBeenCalled()
    expect(screen.getByRole('link', { name: 'Test Dataset' })).not.toContainElement(trigger)
  },
)

it('withholds tag editing without either dataset edit or workspace tag management permission', async () => {
  const { user } = setup({ permission_keys: [DatasetACLPermission.Readonly] })
  const trigger = screen.getByRole('combobox', { name: /^common\.tag\.noTag/ })
  expect(trigger).toBeDisabled()
  await user.click(trigger)
  expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  expect(api.bindTags).not.toHaveBeenCalled()
})

it('opens access configuration from the real card menu', async () => {
  const { user } = setup({ permission_keys: [DatasetACLPermission.AccessConfig] })
  await user.click(screen.getByRole('button', { name: /common\.operation\.moreActionsFor/ }))
  await user.click(
    await screen.findByRole('menuitem', { name: 'navigation.settings.resourceAccess' }),
  )
  expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(
    `/datasets/${TEST_DATASET_ID}/access-config`,
  )
})

describe('Intent prefetching', () => {
  it('prefetches dataset detail and first-page documents on sustained hover, ignores fast sweeps, and deduplicates repeat hovers', async () => {
    const { queryClient, dataset } = setup({ runtime_mode: 'general' })
    const link = screen.getByRole('link', { name: dataset.name })
    const expectedDetailKey = consoleQuery.datasets.byDatasetId.get.queryKey({
      input: { params: { dataset_id: TEST_DATASET_ID } },
    })
    const expectedDocsKey = consoleQuery.datasets.byDatasetId.documents.get.queryKey({
      input: {
        params: { dataset_id: TEST_DATASET_ID },
        query: getDefaultDocumentListQuery(),
      },
    })

    vi.useFakeTimers()
    try {
      // Fast pointer sweep triggers 0 prefetch calls.
      fireEvent.pointerEnter(link)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(100)
      })
      fireEvent.pointerLeave(link)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(200)
      })
      expect(api.datasetDetail).not.toHaveBeenCalled()
      expect(api.documents).not.toHaveBeenCalled()

      // Sustained hover populates both destination cache keys.
      fireEvent.pointerEnter(link)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(150)
      })
      expect(api.datasetDetail).toHaveBeenCalledTimes(1)
      expect(api.documents).toHaveBeenCalledTimes(1)
      expect(queryClient.getQueryData(expectedDetailKey)).toMatchObject({ id: TEST_DATASET_ID })
      expect(queryClient.getQueryData(expectedDocsKey)).toMatchObject({ page: 1, limit: 10 })

      // Repeated hover within staleTime triggers 0 additional requests.
      fireEvent.pointerLeave(link)
      fireEvent.pointerEnter(link)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(150)
      })
      expect(api.datasetDetail).toHaveBeenCalledTimes(1)
      expect(api.documents).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('prefetches dataset detail and recall queries on sustained focus for external providers', async () => {
    const { queryClient, dataset } = setup({
      provider: 'external',
      permission_keys: [DatasetACLPermission.RetrievalRecall],
    })
    const link = screen.getByRole('link', { name: dataset.name })
    const expectedQueriesKey = consoleQuery.datasets.byDatasetId.queries.get.queryKey({
      input: { params: { dataset_id: TEST_DATASET_ID }, query: { limit: 10, page: 1 } },
    })

    vi.useFakeTimers()
    try {
      fireEvent.focus(link)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(PREFETCH_INTENT_DELAY_MS)
      })
      expect(api.datasetDetail).toHaveBeenCalledTimes(1)
      expect(api.queries).toHaveBeenCalledTimes(1)
      expect(api.documents).not.toHaveBeenCalled()
      expect(queryClient.getQueryData(expectedQueriesKey)).toMatchObject({ page: 1, limit: 10 })
    } finally {
      vi.useRealTimers()
    }
  })

  it('omits document prefetch for unpublished pipelines and skips preview-only datasets', async () => {
    const unpublished = createDatasetFixture({
      id: 'unpublished-dataset',
      name: 'Unpublished Pipeline',
      runtime_mode: 'rag_pipeline',
      is_published: false,
      permission_keys: [DatasetACLPermission.Edit],
    })
    const previewOnly = createDatasetFixture({
      id: 'preview-only-dataset',
      name: 'Preview Only Dataset',
      maintainer: 'another-user',
      permission_keys: [DatasetACLPermission.Preview],
    })
    renderWithConsoleQuery(
      <>
        <AppToaster />
        <DatasetCard onDelete={vi.fn()} dataset={unpublished} />
        <DatasetCard onDelete={vi.fn()} dataset={previewOnly} />
      </>,
      {
        accountProfile: { id: 'user-1' },
        workspacePermissionKeys: [],
        systemFeatures: { rbac_enabled: true },
      },
    )

    const unpublishedLink = screen.getByRole('link', { name: 'Unpublished Pipeline' })
    const previewButton = screen.getByRole('button', { name: 'Preview Only Dataset' })

    vi.useFakeTimers()
    try {
      fireEvent.pointerEnter(unpublishedLink)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(150)
      })
      expect(api.datasetDetail).toHaveBeenCalledTimes(1)
      expect(api.documents).not.toHaveBeenCalled()

      // Preview-only card must not prefetch anything on hover or focus.
      fireEvent.pointerEnter(previewButton)
      fireEvent.focus(previewButton)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(200)
      })
      expect(api.datasetDetail).toHaveBeenCalledTimes(1)
      expect(api.documents).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })
})
