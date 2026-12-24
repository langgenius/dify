import { screen, within } from '@testing-library/react'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { consoleQuery } from '@/service/console'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { createTestQueryClient } from '@/test/query-client'
import { DeployedEnvironmentAccessPoints } from '../deployed-environment-access-points'
import { seedAccessPointQueries } from './access-point-query-fixtures'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

function render(ui: React.ReactElement) {
  const queryClient = createTestQueryClient()
  seedAccessPointQueries(queryClient, 'app-1', ['staging'])
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
    createAppDetailFixture({ id: 'app-1', mode: 'workflow', site: createAppSiteFixture() }),
  )
  return renderWithConsoleQuery(<NuqsTestingAdapter>{ui}</NuqsTestingAdapter>, { queryClient })
}

describe('DeployedEnvironmentAccessPoints', () => {
  it('renders MCP and Trigger as unsupported without a permanent loading state', () => {
    render(
      <DeployedEnvironmentAccessPoints
        appId="app-1"
        environmentId="staging"
        canManageAccessPoint
      />,
    )

    const mcpCard = screen.getByRole('region', { name: /mcp\.server\.title/ })
    const triggerCard = screen.getByRole('region', { name: /settings\.trigger/ })

    for (const card of [mcpCard, triggerCard]) {
      expect(
        within(card).getByText('deployments.studio.accessPoint.notSupported'),
      ).toBeInTheDocument()
      expect(
        within(card).getByText('deployments.studio.accessPoint.unsupportedInDeployedEnvironment'),
      ).toBeInTheDocument()
      expect(
        within(card).queryByText('deployments.health.ENVIRONMENT_STATUS_FAILED'),
      ).not.toBeInTheDocument()
      expect(card).not.toHaveAttribute('aria-busy')
      expect(card.querySelector('[aria-busy="true"]')).not.toBeInTheDocument()
    }
  })

  it('disables deployed environment controls without management permission', () => {
    render(
      <DeployedEnvironmentAccessPoints
        appId="app-1"
        environmentId="staging"
        canManageAccessPoint={false}
      />,
    )

    for (const control of screen.getAllByRole('switch')) {
      expect(control).toBeChecked()
      expect(control).toHaveAttribute('aria-disabled', 'true')
    }
    expect(screen.getByText('https://staging.api.example.com/v1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'navigation.settings.settings' })).toBeDisabled()
  })

  it('enables deployed environment controls with management permission', () => {
    render(
      <DeployedEnvironmentAccessPoints
        appId="app-1"
        environmentId="staging"
        canManageAccessPoint
      />,
    )

    for (const control of screen.getAllByRole('switch')) {
      expect(control).toBeChecked()
      expect(control).not.toHaveAttribute('aria-disabled', 'true')
    }
    expect(screen.getByText('https://staging.api.example.com/v1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'navigation.settings.settings' })).toBeEnabled()
  })
})
