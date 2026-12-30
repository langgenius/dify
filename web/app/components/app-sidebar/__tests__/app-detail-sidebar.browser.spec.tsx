import { HotkeysProvider } from '@tanstack/react-hotkeys'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { debugModelConfigsStorage } from '@/app/components/app/configuration/debug/storage'
import { ThemeProvider } from '@/features/theme/provider'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { seedWorkspacePermissionsQuery } from '@/test/console/workspace-permissions'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createStepByStepTourService } from '@/test/fixtures/onboarding'
import { createTestNavigation } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import { AppDetailSidebar } from '../app-detail-sidebar'

afterEach(() => debugModelConfigsStorage.reset())

it('makes room only on the configuration page of an app in multi-model debugging', async () => {
  await page.viewport(1024, 720)
  debugModelConfigsStorage.set({ 'app-1': { multiple: true, configs: [] } })
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient)
  seedCurrentWorkspaceQuery(queryClient)
  seedSystemFeatures(queryClient, { deployment_edition: 'COMMUNITY' })
  seedFeatures(queryClient, {})
  seedWorkspacePermissionsQuery(queryClient)
  queryClient.setQueryData(
    consoleQuery.onboarding.stepByStepTour.state.get.queryKey(),
    createStepByStepTourService().state,
  )
  for (const id of ['app-1', 'app-2']) {
    queryClient.setQueryData(
      consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: id } } }),
      createAppDetailFixture({ id, name: 'Test App', mode: 'chat' }),
    )
  }
  const navigation = createTestNavigation({ url: '/app/app-1/configuration' })
  const { container } = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <NuqsTestingAdapter>
        <ThemeProvider defaultPreference="light">
          <HotkeysProvider defaultOptions={{ hotkey: { platform: 'linux' } }}>
            <AppDetailSidebar />
          </HotkeysProvider>
        </ThemeProvider>
      </NuqsTestingAdapter>
    </QueryClientTestProvider>,
    { wrapper: navigation.NavigationProvider },
  )
  const view = () =>
    container.querySelector('[data-sidebar-view]')?.getAttribute('data-sidebar-view')

  await expect.poll(view).toBe('collapsed')
  navigation.navigate('/app/app-1/logs')
  await expect.poll(view).toBe('expanded')
  navigation.navigate('/app/app-2/configuration')
  await expect.poll(view).toBe('expanded')
  navigation.navigate('/app/app-1/configuration')
  await expect.poll(view).toBe('collapsed')

  await userEvent.keyboard('{Control>}b{/Control}')
  await expect.poll(view).toBe('expanded')
  debugModelConfigsStorage.set({ 'app-1': { multiple: false, configs: [] } })
  await expect.poll(view).toBe('expanded')
  debugModelConfigsStorage.set({ 'app-1': { multiple: true, configs: [] } })
  await expect.poll(view).toBe('collapsed')
})
