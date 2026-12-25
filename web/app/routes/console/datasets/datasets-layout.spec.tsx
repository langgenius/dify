import { screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { Component as DatasetsLayout } from './datasets-layout'

function renderDatasetsLayout(
  pathname: string,
  options?: Parameters<typeof renderWithConsoleQuery>[1],
) {
  const router = createMemoryRouter(
    [
      {
        path: '/datasets',
        Component: DatasetsLayout,
        children: [
          { index: true, element: <div>Datasets index</div> },
          { path: '*', element: <div>Datasets content</div> },
        ],
      },
    ],
    { initialEntries: [pathname] },
  )

  return {
    router,
    ...renderWithConsoleQuery(<RouterProvider router={router} />, options),
  }
}

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.summary.get': () => new Promise(() => {}),
      'workspaces.current.rbac.myPermissions.get': () => new Promise(() => {}),
    }),
  }
})

it.each([{ currentWorkspace: null }, { workspacePermissionKeys: null }])(
  'waits for access data before redirecting a creation route: %o',
  (options) => {
    const { router } = renderDatasetsLayout('/datasets/create', options)
    expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
    expect(screen.queryByText('Datasets content')).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/datasets/create')
  },
)

it.each([
  { pathname: '/datasets', expectedText: 'Datasets index', options: { currentWorkspace: null } },
  {
    pathname: '/datasets',
    expectedText: 'Datasets index',
    options: { workspacePermissionKeys: null },
  },
  {
    pathname: '/datasets/dataset-1/documents',
    expectedText: 'Datasets content',
    options: { currentWorkspace: null },
  },
  {
    pathname: '/datasets/dataset-1/documents',
    expectedText: 'Datasets content',
    options: { workspacePermissionKeys: null },
  },
])(
  'renders non-guarded routes immediately while workspace or permissions are pending: $pathname $options',
  ({ pathname, expectedText, options }) => {
    const { router } = renderDatasetsLayout(pathname, options)
    expect(screen.getByText(expectedText)).toBeInTheDocument()
    expect(screen.queryByRole('progressbar', { name: 'common.loading' })).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe(pathname)
  },
)

it('allows the dataset list without create or connect permissions', () => {
  const { router } = renderDatasetsLayout('/datasets', { workspacePermissionKeys: [] })
  expect(screen.getByText('Datasets index')).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/datasets')
})

it.each([
  ['/datasets/create', 'dataset.create_and_management'],
  ['/datasets/create-from-pipeline', 'dataset.create_and_management'],
  ['/datasets/create/draft', 'dataset.create_and_management'],
  ['/datasets/new/create', 'dataset.create_and_management'],
  ['/datasets/connect', 'dataset.external.connect'],
  ['/datasets/connect/', 'dataset.external.connect'],
  ['/datasets/connect/provider', 'dataset.external.connect'],
])('requires the matching permission for %s', async (pathname, permission) => {
  const otherPermission =
    permission === 'dataset.external.connect'
      ? 'dataset.create_and_management'
      : 'dataset.external.connect'
  const { router: deniedRouter, unmount } = renderDatasetsLayout(pathname, {
    workspacePermissionKeys: [otherPermission],
  })
  expect(screen.queryByText('Datasets content')).not.toBeInTheDocument()
  await waitFor(() => expect(deniedRouter.state.location.pathname).toBe('/datasets'))
  unmount()

  const { router: allowedRouter } = renderDatasetsLayout(pathname, {
    workspacePermissionKeys: [permission],
  })
  expect(screen.getByText('Datasets content')).toBeInTheDocument()
  expect(allowedRouter.state.location.pathname).toBe(pathname)
})

it('leaves New RAG source authorization to the knowledge-space route', () => {
  const { router } = renderDatasetsLayout('/datasets/new/space-1/sources/new', {
    workspacePermissionKeys: [],
  })
  expect(screen.getByText('Datasets content')).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/datasets/new/space-1/sources/new')
})
