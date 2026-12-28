import { zAppPagination } from '@dify/contracts/api/console/apps/zod.gen'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { useRememberStudioListHref } from '@/app/components/apps/list-navigation-state'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import MainNavLink from '../components/nav-link'

const emptyAppsPage = zAppPagination.parse({
  data: [],
  page: 1,
  limit: 30,
  has_more: false,
  total: 0,
})

const fake = setupFakeApi({
  console: {
    apps: {
      get: () => emptyAppsPage,
      starred: { get: () => emptyAppsPage },
    },
  },
})

function RememberedAppsLink() {
  useRememberStudioListHref('/apps', '/apps?category=workflow&tagIDs=tag-1')
  return (
    <MainNavLink
      pathname="/datasets"
      item={{
        href: '/apps',
        label: 'Studio',
        icon: 'i-ri-apps-line',
        activeIcon: 'i-ri-apps-fill',
        active: (pathname) => pathname === '/apps',
      }}
    />
  )
}

it('prefetches remembered route queries on focus and navigates without scroll or focus loss', async () => {
  const { router, NavigationProvider } = createTestNavigation({ url: '/datasets' })
  const queryClient = createTestQueryClient()
  seedCurrentWorkspaceQuery(queryClient, { id: 'workspace-1' })

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NavigationProvider>
        <RememberedAppsLink />
      </NavigationProvider>
    </QueryClientTestProvider>,
  )

  const link = screen.getByRole('link', { name: 'Studio' })
  await expect.element(link).toHaveAttribute('href', '/apps?category=workflow&tagIDs=tag-1')
  await userEvent.tab()
  await expect.element(link).toHaveFocus()

  await vi.waitFor(() => {
    expect(fake.console.apps.get).toHaveBeenCalledWith(
      expect.objectContaining({
        query: expect.objectContaining({
          mode: 'workflow',
          tag_ids: ['tag-1'],
        }),
      }),
    )
    expect(fake.console.apps.starred.get).toHaveBeenCalledWith(
      expect.objectContaining({
        query: expect.objectContaining({
          mode: 'workflow',
          tag_ids: ['tag-1'],
        }),
      }),
    )
  })

  await userEvent.keyboard('{Enter}')

  expect(router.push).toHaveBeenCalledWith(
    '/apps?category=workflow&tagIDs=tag-1',
    expect.objectContaining({ preventScrollReset: true }),
  )
  await expect.element(link).toHaveFocus()
  queryClient.clear()
})
