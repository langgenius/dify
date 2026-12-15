import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import DataSourcePluginActions from '@/app/components/header/account-setting/data-source-page-new/plugin-actions'
import ProviderCardActions from '@/app/components/header/account-setting/model-provider-page/provider-added-card/provider-card-actions'
import { normalizeInstalledPluginDetail } from '@/service/use-plugins'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createPluginEntity } from '@/test/fixtures/plugin'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import DetailHeader from '../../plugin-detail-panel/detail-header'
import Action from '../../plugin-item/action'
import { PluginCategoryEnum } from '../../types'

const plugin = createPluginEntity({
  source: 'github',
  meta: { repo: 'owner/repo', version: 'v1.0.0', package: 'plugin.difypkg' },
})
const detail = normalizeInstalledPluginDetail({
  ...plugin,
  declaration: { ...plugin.declaration, category: PluginCategoryEnum.model },
})

// Any other request, including provider detail loading or GitHub release lookup, fails the test.
setupFakeApi({
  console: {
    workspaces: {
      current: {
        plugin: {
          permission: {
            fetch: {
              get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
            },
          },
          autoUpgrade: {
            fetch: {
              get: () => ({
                category: 'model',
                auto_upgrade: {
                  strategy_setting: 'disabled',
                  upgrade_mode: 'all',
                  upgrade_time_of_day: 0,
                  include_plugins: [],
                  exclude_plugins: [],
                },
              }),
            },
          },
        },
      },
    },
  },
})

const badge = 'billing.upgradeBtn.encourageShort'

it.each([
  {
    entry: 'plugin list',
    action: 'plugin.action.checkForUpdates',
    ui: (
      <Action
        author={detail.declaration.author}
        category={detail.declaration.category}
        pluginName={detail.name}
        pluginUniqueIdentifier={detail.plugin_unique_identifier}
        meta={detail.meta}
        isShowFetchNewVersion
        isShowInfo
        isShowDelete={false}
      />
    ),
  },
  {
    entry: 'plugin details',
    action: 'plugin.detailPanel.operation.update',
    ui: <DetailHeader detail={detail} />,
  },
  {
    entry: 'data source',
    action: 'plugin.detailPanel.operation.update',
    ui: <DataSourcePluginActions detail={detail} />,
  },
  {
    entry: 'model provider menu',
    action: 'plugin.detailPanel.operation.checkUpdate',
    ui: (
      <ProviderCardActions
        summary={{ ...plugin, installation_id: plugin.id }}
        providerLabel="Provider Plugin"
      />
    ),
  },
])(
  'opens pricing from the restricted Cloud $entry without fetching releases',
  async ({ ui, action }) => {
    await page.viewport(1024, 720)
    const { wrapper } = createConsoleQueryWrapper({
      systemFeatures: { deployment_edition: 'CLOUD' },
      features: { plugin_github_install_enabled: false },
      workspacePermissionKeys: ['plugin.install'],
    })
    const { wrapper: UrlProvider, onUrlUpdate } = createNuqsTestWrapper()
    await render(<UrlProvider>{ui}</UrlProvider>, { wrapper })

    const fromMenu = action === 'plugin.detailPanel.operation.checkUpdate'
    if (fromMenu) {
      await page.getByRole('button', { name: 'plugin.detailPanel.operation.moreActions' }).click()
    }
    const trigger = page.getByRole(fromMenu ? 'menuitem' : 'button', { name: action, exact: false })
    await expect.element(trigger.getByText(badge)).toBeVisible()
    await trigger.click()
    await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
    await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  },
)

it('keeps plugin info available but hides GitHub updates under Marketplace-only policy', async () => {
  const { wrapper } = createConsoleQueryWrapper({
    systemFeatures: {
      deployment_edition: 'CLOUD',
      plugin_installation_permission: { restrict_to_marketplace_only: true },
    },
    features: { plugin_github_install_enabled: true },
  })
  const { wrapper: UrlProvider } = createNuqsTestWrapper()
  await render(
    <UrlProvider>
      <DetailHeader detail={detail} />
    </UrlProvider>,
    { wrapper },
  )

  await expect
    .element(
      page.getByRole('button', { name: 'plugin.detailPanel.operation.update', exact: false }),
    )
    .not.toBeInTheDocument()
  await page.getByRole('button', { name: 'plugin.detailPanel.operation.moreActions' }).click()
  await expect
    .element(page.getByRole('menuitem', { name: 'plugin.detailPanel.operation.info' }))
    .toBeVisible()
  await expect
    .element(
      page.getByRole('menuitem', {
        name: 'plugin.detailPanel.operation.checkUpdate',
        exact: false,
      }),
    )
    .not.toBeInTheDocument()
  await expect.element(page.getByText(badge)).not.toBeInTheDocument()
})
