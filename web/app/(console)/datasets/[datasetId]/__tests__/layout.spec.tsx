import { QueryClient, useQuery } from '@tanstack/react-query'
import { screen, waitFor } from '@testing-library/react'
import { useDatasetDetailContext } from '@/context/dataset-detail'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/query-data'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetDetailLayout from '../layout'

const navigation = createTestNavigation({
  url: '/datasets/dataset-1/documents',
  params: { datasetId: 'dataset-1' },
})
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const mocks = vi.hoisted(() => ({
  getDataset: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.get': mocks.getDataset,
    }),
  }
})

const createClientQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 1000 * 60 * 5,
      },
    },
  })

const createDataset = (overrides: Parameters<typeof createDatasetFixture>[0] = {}) =>
  createDatasetFixture({
    id: 'dataset-1',
    name: 'Dataset 1',
    provider: 'vendor',
    runtime_mode: 'general',
    is_published: true,
    permission_keys: Object.values(DatasetACLPermission),
    ...overrides,
  })

describe('DatasetDetailLayout (SPA)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    document.title = ''
    mocks.getDataset.mockResolvedValue(createDataset())
  })

  it('fetches dataset detail once on the client and shares cache between sidebar and child routes', async () => {
    function SidebarProbe() {
      const { data } = useQuery(
        consoleQuery.datasets.byDatasetId.get.queryOptions({
          input: { params: { dataset_id: 'dataset-1' } },
        }),
      )
      return <div>{data ? `Sidebar: ${data.name}` : 'Sidebar loading'}</div>
    }

    function DatasetChild() {
      const { dataset: contextDataset } = useDatasetDetailContext()
      return <div>{contextDataset?.name} child</div>
    }

    renderWithConsoleQuery(
      <>
        <SidebarProbe />
        <DatasetDetailLayout>
          <DatasetChild />
        </DatasetDetailLayout>
      </>,
      {
        queryClient: createClientQueryClient(),
        currentWorkspace: { id: 'workspace-1' },
        accountProfile: { id: 'user-1' },
        workspacePermissionKeys: [],
        systemFeatures: { rbac_enabled: true },
      },
    )

    expect(await screen.findByText('Dataset 1 child')).toBeInTheDocument()
    expect(screen.getByText('Sidebar: Dataset 1')).toBeInTheDocument()
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(mocks.getDataset).toHaveBeenCalledTimes(1)
  })

  it.each([403, 404])('redirects to /datasets when client fetch returns %s', async (status) => {
    mocks.getDataset.mockRejectedValue(createHttpError(new Response(null, { status })))

    renderWithConsoleQuery(
      <DatasetDetailLayout>
        <div>Knowledge page content</div>
      </DatasetDetailLayout>,
      {
        queryClient: createClientQueryClient(),
        currentWorkspace: { id: 'workspace-1' },
        accountProfile: { id: 'user-1' },
        workspacePermissionKeys: [],
        systemFeatures: { rbac_enabled: true },
      },
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/datasets')
    })
    expect(screen.queryByText('Knowledge page content')).not.toBeInTheDocument()
  })
})
