import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import AppDetailSection from '../../app-detail-section'

const navigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

let currentApp = createAppDetailFixture({ name: 'First app' })
const mockConsoleState = vi.hoisted(() => ({
  current: {
    userProfile: { id: 'user-1' },
    workspacePermissionKeys: [] as string[],
  },
}))

vi.mock('@/context/permission-state', async () => {
  const { createPermissionStateModuleMock } = await import('@/test/console/state-fixture')
  return createPermissionStateModuleMock(() => mockConsoleState.current)
})

vi.mock('@/app/components/app/use-export-app-dsl', () => ({
  useExportAppDsl: () => ({ exportAppDsl: vi.fn(), isExporting: false }),
  useExportWorkflowAppDsl: () => ({ exportWorkflowAppDsl: vi.fn(), isExporting: false }),
}))

vi.mock('@/app/components/workflow/collaboration/core/collaboration-manager', () => ({
  collaborationManager: { onAppMetaUpdate: () => () => {} },
}))

describe('AppInfoView identity in the app detail sidebar', () => {
  beforeEach(() => {
    navigation.navigate(`/app/${TEST_APP_ID}/configuration`)
    currentApp = createAppDetailFixture({
      name: 'First app',
      permission_keys: ['app.acl.edit', 'app.acl.view_layout'],
    })
  })

  it('keeps transient state for the same app and clears it when the app changes', async () => {
    const user = userEvent.setup()
    const queryClient = createConsoleQueryClient()
    const seed = () =>
      queryClient.setQueryData(
        consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: currentApp.id } } }),
        currentApp,
      )
    seed()
    const view = renderWithConsoleQuery(<AppDetailSection />, {
      queryClient,
      systemFeatures: { rbac_enabled: false, enable_app_deploy: false },
      features: {},
    })

    await user.click(screen.getByRole('button', { name: /moreActionsFor/ }))
    await user.click(await screen.findByRole('menuitem', { name: 'app.editApp' }))
    const name = await screen.findByRole('textbox', { name: 'app.newApp.name' })
    await user.clear(name)
    await user.type(name, 'Unsaved draft')

    currentApp = { ...currentApp, name: 'Renamed app' }
    await act(async () => {
      seed()
    })
    view.rerender(<AppDetailSection />)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(name).toHaveValue('Unsaved draft')
    expect(name).toHaveFocus()

    currentApp = createAppDetailFixture({ id: 'app-2', name: 'Second app' })
    seed()
    act(() => navigation.navigate('/app/app-2/configuration'))
    view.rerender(<AppDetailSection />)
    expect(screen.getByText('Second app')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('returns focus to the actions trigger after a menu-opened dialog is dismissed', async () => {
    const user = userEvent.setup()
    const queryClient = createConsoleQueryClient()
    queryClient.setQueryData(
      consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: currentApp.id } } }),
      currentApp,
    )
    renderWithConsoleQuery(<AppDetailSection />, {
      queryClient,
      systemFeatures: { rbac_enabled: false, enable_app_deploy: false },
      features: {},
    })

    const trigger = screen.getByRole('button', { name: /moreActionsFor/ })
    await user.click(trigger)
    await user.click(await screen.findByRole('menuitem', { name: 'app.editApp' }))
    expect(await screen.findByRole('textbox', { name: 'app.newApp.name' })).toHaveFocus()
    await user.keyboard('{Escape}')

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(trigger).toHaveFocus()
  })
})
