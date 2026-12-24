import type { MarketplaceCollection } from '@dify/contracts/marketplace'
import type { ReactNode } from 'react'
import type { Plugin } from '@/app/components/plugins/types'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useEffect, useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  createPluginInstallPermissionStore,
  PluginInstallPermissionContext,
} from '@/app/components/plugins/install-plugin/hooks/use-plugin-install-permission'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { createMarketplacePluginFixture, createPluginEntity } from '@/test/fixtures/plugin'
import List from '../index'

// A contract-valid manifest for the marketplace package the installer reads.
const manifest = {
  author: 'Dify',
  category: 'tool' as const,
  created_at: '2026-06-01T00:00:00Z',
  description: { en_US: 'Plugin description' },
  icon: 'icon.svg',
  label: { en_US: 'Plugin label' },
  meta: { version: '1.0.0' },
  name: 'plugin-entity',
  plugins: {},
  resource: { memory: 0 },
  tags: [],
  version: '1.0.0',
}
const collection: MarketplaceCollection = {
  name: 'featured',
  label: { en_US: 'Featured plugins' },
  description: { en_US: 'A curated collection' },
  rule: 'featured',
  created_at: '2026-06-01T00:00:00Z',
  updated_at: '2026-06-01T00:00:00Z',
  searchable: false,
  search_params: {},
}
const featuredPlugin = createMarketplacePluginFixture({
  plugin_id: 'dify/featured-plugin',
  name: 'featured-plugin',
  label: { en_US: 'Featured plugin' },
})
const baseProps = {
  marketplaceCollections: [collection],
  marketplaceCollectionPluginsMap: { featured: [featuredPlugin] },
}

async function renderList(
  plugins?: Plugin[],
  showInstallButton = false,
  content: ReactNode = (
    <List {...baseProps} plugins={plugins} showInstallButton={showInstallButton} />
  ),
) {
  await page.viewport(1280, 900)
  onTestFinished(
    installFakeApi({
      console: {
        workspaces: {
          current: {
            plugin: {
              list: {
                installations: {
                  ids: {
                    post: () => ({
                      plugins: [
                        createPluginEntity({
                          id: 'installed-plugin-id',
                          plugin_id: 'dify/installed-plugin',
                          plugin_unique_identifier: 'dify/installed-plugin:1.0.0@test',
                        }),
                      ],
                    }),
                  },
                },
              },
              marketplace: {
                pkg: {
                  get: () => ({ manifest }),
                },
              },
              tasks: { get: () => ({ tasks: [] }) },
              permission: {
                fetch: {
                  get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
                },
              },
            },
          },
        },
      },
    }),
  )
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  seedModelProviderQueries(queryClient)
  const permissions = createPluginInstallPermissionStore({ canInstallPlugin: true })
  return render(
    <ConsoleProvider>
      <PluginInstallPermissionContext value={permissions}>
        <NuqsTestingAdapter>{content}</NuqsTestingAdapter>
      </PluginInstallPermissionContext>
    </ConsoleProvider>,
  )
}

it('replaces collection cards with the empty state when a search has no matches', async () => {
  const screen = await renderList([])
  await expect.element(screen.getByText('plugin.marketplace.noPluginFound')).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'Featured plugin' }))
    .not.toBeInTheDocument()
})

it('uses the installed-plugin response to prevent reinstallation while an available plugin opens the real installer', async () => {
  const screen = await renderList(
    [
      createMarketplacePluginFixture({
        plugin_id: 'dify/installed-plugin',
        name: 'installed-plugin',
        label: { en_US: 'Installed plugin' },
      }),
      createMarketplacePluginFixture({
        plugin_id: 'dify/available-plugin',
        name: 'available-plugin',
        label: { en_US: 'Available plugin' },
      }),
    ],
    true,
  )
  await screen
    .getByRole('button', { name: 'Installed plugin', exact: true })
    .hover({ position: { x: 20, y: 20 } })
  await expect
    .element(screen.getByRole('button', { name: 'plugin.task.installed', exact: true }))
    .toBeDisabled()
  await screen
    .getByRole('button', { name: 'Available plugin', exact: true })
    .hover({ position: { x: 20, y: 20 } })
  await screen
    .getByRole('button', { name: 'plugin.detailPanel.operation.install', exact: true })
    .click()
  await expect
    .element(screen.getByRole('dialog', { name: 'plugin.installModal.installPlugin' }))
    .toBeVisible()
})

function ListThatLeavesOutInstalled({ first, next }: { first: Plugin[]; next: Plugin[] }) {
  const [plugins, setPlugins] = useState(first)
  useEffect(() => {
    const refresh = () => setPlugins(next)
    window.addEventListener('test:refresh-list', refresh)
    return () => window.removeEventListener('test:refresh-list', refresh)
  }, [next])
  return <List {...baseProps} plugins={plugins} showInstallButton />
}

const availablePlugin = createMarketplacePluginFixture({
  plugin_id: 'dify/available-plugin',
  name: 'available-plugin',
  label: { en_US: 'Available plugin' },
})
const refreshList = () => window.dispatchEvent(new Event('test:refresh-list'))

it('keeps the detail dialog of a plugin whose card leaves the list', async () => {
  const screen = await renderList(
    undefined,
    true,
    <ListThatLeavesOutInstalled first={[availablePlugin]} next={[featuredPlugin]} />,
  )
  await screen
    .getByRole('button', { name: 'Available plugin' })
    .click({ position: { x: 20, y: 20 } })
  const frame = screen.getByTitle(/^available-plugin/)
  await expect.element(frame).toBeInTheDocument()
  const frameElement = frame.element()

  refreshList()

  await expect
    .poll(() => document.querySelector('[data-marketplace-card="dify/featured-plugin"]'))
    .not.toBeNull()
  expect(document.querySelector('[data-marketplace-card="dify/available-plugin"]')).toBeNull()
  await expect.element(screen.getByRole('dialog', { name: /available-plugin/ })).toBeVisible()
  expect(frame.element()).toBe(frameElement)

  await screen.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
})

it('keeps the installer of a plugin whose card leaves the list', async () => {
  const screen = await renderList(
    undefined,
    true,
    <ListThatLeavesOutInstalled first={[availablePlugin]} next={[featuredPlugin]} />,
  )
  await screen
    .getByRole('button', { name: 'Available plugin', exact: true })
    .hover({ position: { x: 20, y: 20 } })
  await screen.getByRole('button', { name: 'plugin.detailPanel.operation.install' }).click()
  const installer = screen.getByRole('dialog', { name: 'plugin.installModal.installPlugin' })
  await expect.element(installer).toBeVisible()

  refreshList()

  await expect
    .poll(() => document.querySelector('[data-marketplace-card="dify/available-plugin"]'))
    .toBeNull()
  await expect.element(installer).toBeVisible()
})
