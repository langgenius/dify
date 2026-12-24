import { QueryClient, useQuery } from '@tanstack/react-query'
import { screen, waitFor } from '@testing-library/react'
import { useDatasetDetailContext } from '@/context/dataset-detail'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetDetailLayout from '../layout'

const mocks = vi.hoisted(() => ({
  getDataset: vi.fn(),
  pathname: '/datasets/dataset-1/documents',
  usePathname: vi.fn(),
  replace: vi.fn(),
}))

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    pathname: () => mocks.usePathname(),
    params: () => ({ datasetId: 'dataset-1' }),
    navigation: () => ({ replace: mocks.replace }),
  })
})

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
    mocks.pathname = '/datasets/dataset-1/documents'
    mocks.usePathname.mockImplementation(() => mocks.pathname)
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
    expect(mocks.replace).not.toHaveBeenCalled()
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
      expect(mocks.replace).toHaveBeenCalledWith('/datasets')
    })
    expect(screen.queryByText('Knowledge page content')).not.toBeInTheDocument()
  })
})
