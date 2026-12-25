import { screen, within } from '@testing-library/react'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { consoleQuery } from '@/service/console'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/query-data'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer } from '@/test/navigation'
import { createTestQueryClient } from '@/test/query-client'
import { DeployedEnvironmentAccessPoints } from '../deployed-environment-access-points'
import { seedAccessPointQueries } from './access-point-query-fixtures'

const renderWithConsoleQuery = createRouterTestRenderer(renderWithConsoleQueryWithoutRouter)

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
  it('serves MCP and Trigger from the environment settings', () => {
    render(
      <DeployedEnvironmentAccessPoints
        appId="app-1"
        environmentId="staging"
        canManageAccessPoint
      />,
    )

    const mcpCard = screen.getByRole('region', { name: /mcp\.server\.title/ })
    const triggerCard = screen.getByRole('region', { name: /settings\.trigger/ })

    expect(
      within(mcpCard).getByText('https://staging.api.example.com/environment/mcp/mcp-code/mcp'),
    ).toBeInTheDocument()
    expect(
      within(triggerCard).getByText('appOverview.overview.triggerInfo.triggerStatusDescription'),
    ).toBeInTheDocument()
    for (const card of [mcpCard, triggerCard]) {
      expect(
        within(card).queryByText('deployments.studio.accessPoint.notSupported'),
      ).not.toBeInTheDocument()
      expect(card.querySelector('[aria-busy="true"]')).not.toBeInTheDocument()
    }
  })

  it('rules out Web App, API and MCP while the serving version starts from triggers', async () => {
    const queryClient = createTestQueryClient()
    seedAccessPointQueries(queryClient, 'app-1', ['staging'])
    queryClient.setQueryData(
      consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
      createAppDetailFixture({ id: 'app-1', mode: 'workflow', site: createAppSiteFixture() }),
    )
    queryClient.setQueryData(
      consoleQuery.enterprise.appDeploy.accessService.getEnvironmentMcpServer.queryKey({
        input: { params: { app_id: 'app-1', environment_id: 'staging' } },
      }),
      { enabled: true, server_code: 'mcp-code', url: 'https://x/mcp', trigger_workflow: true },
    )
    queryClient.setQueryData(
      consoleQuery.enterprise.appDeploy.accessService.listEnvironmentTriggers.queryKey({
        input: { params: { app_id: 'app-1', environment_id: 'staging' } },
      }),
      {
        data: [
          {
            node_id: 'hook',
            title: 'Published webhook',
            trigger_type: 'trigger-webhook',
            status: 'enabled',
            webhook_url:
              'https://staging.trigger.example.com/environment/trigger/webhook/1234567890abcdef',
          },
        ],
      },
    )
    renderWithConsoleQuery(
      <NuqsTestingAdapter>
        <DeployedEnvironmentAccessPoints
          appId="app-1"
          environmentId="staging"
          canManageAccessPoint
        />
      </NuqsTestingAdapter>,
      { queryClient },
    )

    expect(
      await screen.findByText('deployments.studio.accessPoint.triggerExclusiveNotice'),
    ).toBeInTheDocument()
    // Seeded as switched on, yet none of them serves; the trigger node switch stays usable.
    const checked = screen
      .getAllByRole('switch')
      .filter((control) => control.getAttribute('aria-checked') === 'true')
    expect(checked.map((control) => control.getAttribute('aria-label'))).toEqual([
      'Published webhook',
    ])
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

  it('omits the trigger card for deployed Chatflow apps', () => {
    const queryClient = createTestQueryClient()
    seedAccessPointQueries(queryClient, 'app-1', ['staging'])
    queryClient.setQueryData(
      consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
      createAppDetailFixture({ id: 'app-1', mode: 'advanced-chat', site: createAppSiteFixture() }),
    )
    renderWithConsoleQuery(
      <NuqsTestingAdapter>
        <DeployedEnvironmentAccessPoints
          appId="app-1"
          environmentId="staging"
          canManageAccessPoint
        />
      </NuqsTestingAdapter>,
      { queryClient },
    )

    expect(screen.getByRole('region', { name: /mcp\.server\.title/ })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: /settings\.trigger/ })).not.toBeInTheDocument()
  })
})
