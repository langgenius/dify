import { HotkeysProvider } from '@tanstack/react-hotkeys'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { DetailSidebarFrame } from '@/app/components/detail-sidebar'
import { ThemeProvider } from '@/features/theme/provider'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createStepByStepTourService } from '@/test/fixtures/onboarding'
import { createTestNavigation } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import MainNavLayout from '../main-nav-layout'

// boundary: Agent navigation is controlled by a deployment flag outside the route layout.
vi.mock('@/features/agent-v2/feature-flag', () => ({ isAgentV2Enabled: () => true }))

// boundary: the widget key is supplied by the deployment environment.
vi.mock('@dify-ext/cloud-ops/config', () => ({
  ZENDESK_WIDGET_KEY: 'zendesk-key',
  ZENDESK_FIELD_IDS: { ENVIRONMENT: '', VERSION: '', EMAIL: '', WORKSPACE_ID: '', PLAN: '' },
}))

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
  queryClient.setQueryData(
    consoleQuery.onboarding.stepByStepTour.state.get.queryKey(),
    createStepByStepTourService().state,
  )

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter>
        <ThemeProvider defaultPreference="light">
          <HotkeysProvider defaultOptions={{ hotkey: { platform: 'mac' } }}>
            <MainNavLayout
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
  queryClient.setQueryData(
    consoleQuery.onboarding.stepByStepTour.state.get.queryKey(),
    createStepByStepTourService().state,
  )

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter>
        <ThemeProvider defaultPreference="light">
          <HotkeysProvider defaultOptions={{ hotkey: { platform: 'mac' } }}>
            <div className="flex h-dvh flex-col">
              <MainNavLayout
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
