import type { DehydratedState } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { environmentManager, QueryClient, useQuery } from '@tanstack/react-query'
import { act, screen, waitFor } from '@testing-library/react'
import { useContext } from 'use-context-selector'
import DatasetDetailSidebarLayout from '@/app/(commonLayout)/@detailSidebar/datasets/[datasetId]/layout'
import DatasetDetailContext from '@/context/dataset-detail'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { DatasetACLPermission } from '@/utils/permission'
import DatasetDetailLayout from '../layout'

const mocks = vi.hoisted(() => ({
  getDataset: vi.fn(),
  resolveServerApiUrl: vi.fn(),
  pathname: '/datasets/dataset-1/documents',
  usePathname: vi.fn(),
  replace: vi.fn(),
}))

// boundary: Next.js navigation hooks are provided by the App Router runtime.
vi.mock('@/next/navigation', () => ({
  usePathname: () => mocks.usePathname(),
  useRouter: () => ({ replace: mocks.replace }),
}))

// boundary: Server-only API URL resolution reads server runtime configuration.
vi.mock('@/service/console/server', () => ({
  resolveServerConsoleApiUrl: (...args: unknown[]) => mocks.resolveServerApiUrl(...args),
}))

// boundary: Isolate Console network transport while preserving generated query keys and policies.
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

const clients: QueryClient[] = []
const spyOnServerEnvironment = () => vi.spyOn(environmentManager, 'isServer').mockReturnValue(true)
let isServerSpy: ReturnType<typeof spyOnServerEnvironment>

const createClientQueryClient = () => {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 1000 * 60 * 5,
      },
    },
  })
  clients.push(client)
  return client
}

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

const stateOf = (element: ReactElement) =>
  (element as ReactElement<{ state: DehydratedState }>).props.state

const renderHydrated = (element: ReactElement) =>
  renderWithConsoleQuery(element, {
    queryClient: createClientQueryClient(),
    currentWorkspace: { id: 'workspace-1' },
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: [],
    systemFeatures: { rbac_enabled: true },
  })

describe('DatasetDetailLayout (RSC hydration)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    document.title = ''
    mocks.pathname = '/datasets/dataset-1/documents'
    mocks.usePathname.mockImplementation(() => mocks.pathname)
    mocks.resolveServerApiUrl.mockImplementation(
      (path: string) => `https://console.example.com/console/api${path}`,
    )
    mocks.getDataset.mockResolvedValue(createDataset())
    isServerSpy = spyOnServerEnvironment()
  })

  afterEach(() => {
    isServerSpy.mockRestore()
    clients.splice(0).forEach((client) => client.clear())
  })

  it('hydrates dataset detail on the server and mounts child routes immediately without loading flash or duplicate fetch', async () => {
    const dataset = createDataset()
    mocks.getDataset.mockResolvedValue(dataset)

    function DatasetChild() {
      const { dataset: contextDataset } = useContext(DatasetDetailContext)
      return <div>{contextDataset?.name} child</div>
    }

    const element = (await DatasetDetailLayout({
      params: Promise.resolve({ datasetId: 'dataset-1' }),
      children: <DatasetChild />,
    })) as ReactElement

    expect(mocks.resolveServerApiUrl).toHaveBeenCalledWith('/datasets/dataset-1')
    expect(mocks.getDataset).toHaveBeenCalledTimes(1)

    const expectedQueryKey = consoleQuery.datasets.byDatasetId.get.queryKey({
      input: { params: { dataset_id: 'dataset-1' } },
    })
    const clientOptionsQueryKey = consoleQuery.datasets.byDatasetId.get.queryOptions({
      input: { params: { dataset_id: 'dataset-1' } },
      enabled: true,
    }).queryKey
    expect(expectedQueryKey).toEqual(clientOptionsQueryKey)

    const dehydratedState = stateOf(element)
    expect(dehydratedState.queries).toHaveLength(1)
    expect(dehydratedState.queries[0]?.queryKey).toEqual(expectedQueryKey)
    expect(dehydratedState.queries[0]?.state.data).toEqual(dataset)

    isServerSpy.mockReturnValue(false)
    renderHydrated(element)

    expect(screen.getByText('Dataset 1 child')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar', { name: 'common.loading' })).not.toBeInTheDocument()
    expect(mocks.replace).not.toHaveBeenCalled()
    expect(mocks.getDataset).toHaveBeenCalledTimes(1)

    await act(async () => {})
    expect(mocks.getDataset).toHaveBeenCalledTimes(1)
  })

  it('hydrates both the detail sidebar and main layout without loading flash or client refetch when composed together', async () => {
    const dataset = createDataset()
    mocks.getDataset.mockResolvedValue(dataset)

    function SidebarProbe() {
      const { data } = useQuery(
        consoleQuery.datasets.byDatasetId.get.queryOptions({
          input: { params: { dataset_id: 'dataset-1' } },
        }),
      )
      return <div>{data ? `Sidebar: ${data.name}` : 'Sidebar loading'}</div>
    }

    function DatasetChild() {
      const { dataset: contextDataset } = useContext(DatasetDetailContext)
      return <div>{contextDataset?.name} child</div>
    }

    const sidebarElement = (await DatasetDetailSidebarLayout({
      params: Promise.resolve({ datasetId: 'dataset-1' }),
      children: <SidebarProbe />,
    })) as ReactElement
    const detailElement = (await DatasetDetailLayout({
      params: Promise.resolve({ datasetId: 'dataset-1' }),
      children: <DatasetChild />,
    })) as ReactElement

    const serverFetchCount = mocks.getDataset.mock.calls.length
    expect(stateOf(sidebarElement).queries[0]?.queryKey).toEqual(
      stateOf(detailElement).queries[0]?.queryKey,
    )

    isServerSpy.mockReturnValue(false)
    renderHydrated(
      <>
        {sidebarElement}
        {detailElement}
      </>,
    )

    expect(screen.getByText('Sidebar: Dataset 1')).toBeInTheDocument()
    expect(screen.getByText('Dataset 1 child')).toBeInTheDocument()
    expect(screen.queryByText('Sidebar loading')).not.toBeInTheDocument()
    expect(screen.queryByRole('progressbar', { name: 'common.loading' })).not.toBeInTheDocument()
    expect(mocks.getDataset).toHaveBeenCalledTimes(serverFetchCount)

    await act(async () => {})
    expect(mocks.getDataset).toHaveBeenCalledTimes(serverFetchCount)
  })

  it('uses a fresh server QueryClient per request so failed requests never leak cached dataset data', async () => {
    const first = (await DatasetDetailLayout({
      params: Promise.resolve({ datasetId: 'dataset-1' }),
      children: <div>Knowledge page content</div>,
    })) as ReactElement
    expect(stateOf(first).queries).toHaveLength(1)

    mocks.getDataset.mockRejectedValue(createHttpError(new Response(null, { status: 500 })))
    const second = (await DatasetDetailLayout({
      params: Promise.resolve({ datasetId: 'dataset-1' }),
      children: <div>Knowledge page content</div>,
    })) as ReactElement

    expect(stateOf(second).queries).toEqual([])
  })

  it.each([403, 404])(
    'falls back to client-side redirect without failing SSR when server fetch returns %s',
    async (status) => {
      mocks.getDataset.mockRejectedValue(createHttpError(new Response(null, { status })))

      const element = (await DatasetDetailLayout({
        params: Promise.resolve({ datasetId: 'dataset-1' }),
        children: <div>Knowledge page content</div>,
      })) as ReactElement

      expect(mocks.getDataset).toHaveBeenCalledTimes(1)
      expect(stateOf(element).queries).toEqual([])
      expect(mocks.replace).not.toHaveBeenCalled()

      isServerSpy.mockReturnValue(false)
      renderHydrated(element)

      await waitFor(() => {
        expect(mocks.replace).toHaveBeenCalledWith('/datasets')
      })
      expect(screen.queryByText('Knowledge page content')).not.toBeInTheDocument()
    },
  )

  it('recovers on the client without retrying on the server when server fetch returns 500', async () => {
    mocks.getDataset
      .mockRejectedValueOnce(createHttpError(new Response(null, { status: 500 })))
      .mockResolvedValueOnce(createDataset())

    const element = (await DatasetDetailLayout({
      params: Promise.resolve({ datasetId: 'dataset-1' }),
      children: <div>Knowledge page content</div>,
    })) as ReactElement

    expect(mocks.getDataset).toHaveBeenCalledTimes(1)
    expect(stateOf(element).queries).toEqual([])

    isServerSpy.mockReturnValue(false)
    renderHydrated(element)

    expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
    expect(await screen.findByText('Knowledge page content')).toBeInTheDocument()
    expect(mocks.getDataset).toHaveBeenCalledTimes(2)
  })

  it('renders cleanly and falls back to client fetching when the server console API URL is unavailable', async () => {
    mocks.resolveServerApiUrl.mockReturnValue(null)

    const element = (await DatasetDetailLayout({
      params: Promise.resolve({ datasetId: 'dataset-1' }),
      children: <div>Knowledge page content</div>,
    })) as ReactElement

    expect(mocks.getDataset).not.toHaveBeenCalled()
    expect(stateOf(element).queries).toEqual([])

    isServerSpy.mockReturnValue(false)
    renderHydrated(element)

    expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
    expect(await screen.findByText('Knowledge page content')).toBeInTheDocument()
    expect(mocks.getDataset).toHaveBeenCalledTimes(1)
  })
})
