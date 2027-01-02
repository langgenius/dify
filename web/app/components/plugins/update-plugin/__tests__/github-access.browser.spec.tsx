import { Profiler } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import DataSourcePluginActions from '@/app/components/header/account-setting/data-source-page-new/plugin-actions'
import ProviderCardActions from '@/app/components/header/account-setting/model-provider-page/provider-added-card/provider-card-actions'
import { normalizeInstalledPluginDetail } from '@/service/use-plugins'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, setupFakeApi } from '@/test/fake-api'
import { createPluginEntity } from '@/test/fixtures/plugin'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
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
const fake = setupFakeApi({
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
    const onUrlUpdate = vi.fn()
    await render(<QueryTestingAdapter onUrlUpdate={onUrlUpdate}>{ui}</QueryTestingAdapter>, {
      wrapper,
    })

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

const marketplace = {
  ...createPluginEntity({
    id: 'marketplace-id',
    plugin_id: 'test/marketplace',
    plugin_unique_identifier: 'test/marketplace:2.0.0@test',
    version: '2.0.0',
  }),
  declaration: { ...plugin.declaration, category: PluginCategoryEnum.model, version: '2.0.0' },
}

async function renderProviders() {
  const { wrapper } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD', enable_marketplace: true },
    features: { plugin_github_install_enabled: false },
    workspacePermissionKeys: ['plugin.install'],
    pluginPolicy: null,
  })
  const onUrlUpdate = vi.fn()
  const onRender = vi.fn()
  await render(
    <QueryTestingAdapter onUrlUpdate={onUrlUpdate}>
      <Profiler id="marketplace" onRender={onRender}>
        <ProviderCardActions
          summary={{
            ...marketplace,
            installation_id: marketplace.id,
            latestVersion: '3.0.0',
            latestUniqueIdentifier: 'test/marketplace:3.0.0@test',
          }}
          providerLabel="Marketplace provider"
        />
      </Profiler>
      <ProviderCardActions
        summary={{ ...plugin, installation_id: plugin.id }}
        providerLabel="GitHub provider"
      />
    </QueryTestingAdapter>,
    { wrapper },
  )

  await expect.element(page.getByRole('button', { name: '2.0.0' })).toBeVisible()
  const upgrade = page.getByRole('button', { name: badge, exact: false })
  await expect.element(upgrade).toBeVisible()
  return { upgrade, onUrlUpdate, onRender }
}

it('opens pricing from a GitHub provider without rerendering the Marketplace provider', async () => {
  const { upgrade, onUrlUpdate, onRender } = await renderProviders()
  expect(onRender).toHaveBeenCalled()
  onRender.mockClear()
  await upgrade.click()
  await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')
  expect(onRender).not.toHaveBeenCalled()
})

it('discards a pending Marketplace update when the user opens GitHub upgrade pricing', async () => {
  const api = fake.use({
    console: {
      workspaces: {
        current: {
          plugin: {
            list: { installations: { ids: { post: () => ({ plugins: [marketplace] }) } } },
          },
        },
      },
    },
  })
  const pending = hold(api.console.workspaces.current.plugin.list.installations.ids.post)
  const { upgrade, onUrlUpdate } = await renderProviders()
  const update = page.getByRole('button', {
    name: 'plugin.detailPanel.operation.update',
    exact: true,
  })
  await update.click()
  expect(await pending.arrived).toEqual({ body: { plugin_ids: [marketplace.plugin_id] } })
  await expect.element(update).toHaveAttribute('aria-disabled', 'true')
  const updateButton = update.element()
  await upgrade.click()
  await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open')

  pending.release()
  await expect.element(updateButton).not.toHaveAttribute('aria-disabled', 'true')
  await expect
    .element(page.getByRole('dialog', { name: 'plugin.upgrade.title' }))
    .not.toBeInTheDocument()
})

it('keeps plugin info available but hides GitHub updates under Marketplace-only policy', async () => {
  const { wrapper } = createConsoleQueryWrapper({
    systemFeatures: {
      deployment_edition: 'CLOUD',
      plugin_installation_permission: { restrict_to_marketplace_only: true },
    },
    features: { plugin_github_install_enabled: true },
  })
  await render(
    <QueryTestingAdapter>
      <DetailHeader detail={detail} />
    </QueryTestingAdapter>,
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
