import { HotkeysProvider } from '@tanstack/react-hotkeys'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import AppDetailLayout from '@/app/(console)/app/[appId]/layout-main'
import { AppDetailSidebar } from '@/app/components/app-sidebar/app-detail-sidebar'
import { DetailSidebarFrame } from '@/app/components/detail-sidebar'
import { ThemeProvider } from '@/features/theme/provider'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { TEST_APP_ID } from '@/test/console/ids'
import {
  createConsoleQueryWrapper,
  seedFeatures,
  seedSystemFeatures,
} from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, hold, installFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { createTestQueryClient } from '@/test/query-client'
import { AppACLPermission } from '@/utils/permission'
import MainNavLayout from '../main-nav-layout'

// boundary: Agent navigation is controlled by a deployment flag outside the route layout.
vi.mock('@/features/agent-v2/feature-flag', () => ({ isAgentV2Enabled: () => true }))

// boundary: the widget key is supplied by the deployment environment.
vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  ZENDESK_WIDGET_KEY: 'zendesk-key',
}))

async function renderPendingWorkflow() {
  const fake = installFakeApi({
    console: {
      apps: {
        byAppId: {
          get: () =>
            createAppDetailFixture({
              id: TEST_APP_ID,
              mode: 'workflow',
              permission_keys: [AppACLPermission.ViewLayout],
            }),
        },
      },
    },
  })
  onTestFinished(fake)
  const detail = hold(fake.console.apps.byAppId.get)
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper()
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })
  const screen = await render(
    <ConsoleProvider>
      <NuqsTestingAdapter>
        <ThemeProvider defaultPreference="light">
          <HotkeysProvider defaultOptions={{ hotkey: { platform: 'mac' } }}>
            <div className="flex h-dvh flex-col">
              <MainNavLayout initialDetailSidebarMode="expand" detailSidebar={<AppDetailSidebar />}>
                <AppDetailLayout appId={TEST_APP_ID}>
                  <div>Workflow editor</div>
                </AppDetailLayout>
              </MainNavLayout>
            </div>
          </HotkeysProvider>
        </ThemeProvider>
      </NuqsTestingAdapter>
    </ConsoleProvider>,
    { wrapper: NavigationProvider },
  )

  await detail.arrived
  const loading = screen.getByRole('main').getByRole('progressbar', { name: 'common.loading' })
  const sidebarToggle = screen.getByRole('button', {
    name: /^layout\.sidebar\.(collapse|expand)Sidebar$/,
  })
  await expect.element(loading).toBeVisible()
  await expect.element(sidebarToggle, { timeout: 1000 }).not.toBeInTheDocument()
  await expect.element(screen.getByText('Workflow editor')).not.toBeInTheDocument()
  return { screen, detail, fake, loading, sidebarToggle }
}

// spec: app-availability/show-full-page-loading-during-initial-app-access-check
it('shows only the loading state before a locked workflow resolves', async () => {
  const { screen, detail, fake, loading, sidebarToggle } = await renderPendingWorkflow()

  detail.reject(apiError({ status: 403, code: 'app_disabled', message: 'App unavailable' }))

  await expect
    .element(screen.getByRole('heading', { name: 'app.studio.planLocked.title' }))
    .toBeVisible()
  await expect.element(sidebarToggle).not.toBeInTheDocument()
  await expect.element(loading).not.toBeInTheDocument()
  expect(fake.console.apps.byAppId.get).toHaveBeenCalledTimes(1)
})

it('shows the editor and sidebar once an available workflow resolves', async () => {
  const { screen, detail, fake, loading, sidebarToggle } = await renderPendingWorkflow()

  detail.release()

  await expect.element(screen.getByText('Workflow editor')).toBeVisible()
  await expect.element(sidebarToggle).toBeVisible()
  await expect.element(loading).not.toBeInTheDocument()
  expect(fake.console.apps.byAppId.get).toHaveBeenCalledTimes(1)
})

it.each([
  '/app/app-1/overview',
  '/datasets/dataset-1/documents',
  '/snippets/snippet-1',
  '/agents/agent-1/configure',
])('keeps paid Cloud support available when %s replaces the main navigation', async (pathname) => {
  const queryClient = createTestQueryClient(() => new Promise(() => {}))
  seedAccountProfileQuery(queryClient, { email: 'user@example.com' })
  seedCurrentWorkspaceQuery(queryClient)
  seedSystemFeatures(queryClient, { deployment_edition: 'CLOUD' })
  seedFeatures(queryClient, { billing: { subscription: { plan: 'team' } } })

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter>
        <ThemeProvider defaultPreference="light">
          <HotkeysProvider defaultOptions={{ hotkey: { platform: 'mac' } }}>
            <MainNavLayout
              initialDetailSidebarMode="expand"
              detailSidebar={
                <DetailSidebarFrame
                  renderTop={() => <div>Detail sidebar</div>}
                  renderSection={() => <div>Detail navigation</div>}
                />
              }
            >
              <div>Detail content</div>
            </MainNavLayout>
          </HotkeysProvider>
        </ThemeProvider>
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
    { wrapper: createTestNavigation({ url: pathname }).NavigationProvider },
  )

  await expect
    .element(screen.getByRole('button', { name: 'common.userProfile.contactSupport' }))
    .toBeVisible()
  await expect.element(screen.getByText('Detail navigation')).toBeVisible()
  await expect.element(screen.getByRole('main')).toHaveTextContent('Detail content')
  await expect
    .element(screen.getByRole('navigation', { name: 'common.navigation.primary' }))
    .not.toBeInTheDocument()
})

it('skips navigation into main via fragment navigation without capturing pointer focus on main', async () => {
  const queryClient = createTestQueryClient(() => new Promise(() => {}))
  seedAccountProfileQuery(queryClient, { email: 'user@example.com' })
  seedCurrentWorkspaceQuery(queryClient)
  seedSystemFeatures(queryClient)
  seedFeatures(queryClient, { billing: { subscription: { plan: 'team' } } })

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter>
        <ThemeProvider defaultPreference="light">
          <HotkeysProvider defaultOptions={{ hotkey: { platform: 'mac' } }}>
            <div className="flex h-dvh flex-col">
              <MainNavLayout
                initialDetailSidebarMode="expand"
                detailSidebar={
                  <DetailSidebarFrame
                    renderTop={() => <button type="button">Sidebar action</button>}
                    renderSection={() => <a href="/other">Sidebar link</a>}
                  />
                }
              >
                <div className="p-10">
                  <button type="button">First main action</button>
                  <input aria-label="Main input" />
                </div>
              </MainNavLayout>
            </div>
          </HotkeysProvider>
        </ThemeProvider>
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
    { wrapper: createTestNavigation({ url: '/app/app-1/overview' }).NavigationProvider },
  )

  const skipLink = screen.getByRole('link', { name: 'common.navigation.skipToMain' })
  const firstMainAction = screen.getByRole('button', { name: 'First main action' })
  const mainInput = screen.getByRole('textbox', { name: 'Main input' })
  const main = screen.getByRole('main')

  await expect.element(main).not.toHaveAttribute('tabindex')

  await userEvent.tab()
  await expect.element(skipLink).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await userEvent.tab()
  await expect.element(firstMainAction).toHaveFocus()

  await mainInput.click()
  await expect.element(mainInput).toHaveFocus()

  await userEvent.click(main, { position: { x: 8, y: 8 } })
  await expect.element(mainInput).not.toHaveFocus()
  expect(document.activeElement).not.toBe(main.element())
})
