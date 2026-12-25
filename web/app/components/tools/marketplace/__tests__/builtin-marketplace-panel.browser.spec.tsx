import type { MarketplaceCollection } from '@dify/contracts/marketplace'
import { zGetWorkspacesCurrentPluginMarketplacePkgResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { createRef } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { marketplaceLinks } from '@/features/marketplace/links'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createMarketplacePluginFixture, createPluginEntity } from '@/test/fixtures/plugin'
import { createTestNavigation } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { BuiltinMarketplacePanel } from '../builtin-marketplace-panel'

const plugin = createMarketplacePluginFixture({ label: { en_US: 'Weather Tool' }, tags: [] })
const collection: MarketplaceCollection = {
  name: 'featured',
  label: { en_US: 'Featured tools' },
  description: { en_US: 'Recommended tools' },
  rule: '',
  created_at: '',
  updated_at: '',
  searchable: false,
  search_params: {},
}

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          permission: {
            fetch: {
              get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
            },
          },
          installedIds: { get: () => ({ plugin_ids: [] }) },
          list: { installations: { ids: { post: () => ({ plugins: [] }) } } },
        },
      },
    },
  },
  marketplace: {
    collections: () => ({ data: { collections: [collection] } }),
    collectionPlugins: () => ({ data: { plugins: [plugin], total: 1 } }),
    searchAdvanced: () => ({ data: { plugins: [plugin], total: 1 } }),
  },
}))

beforeEach(async () => {
  await page.viewport(1200, 800)
})

const installerApi = (onInstall: () => void) => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          install: {
            marketplace: {
              post: () => {
                onInstall()
                return { all_installed: true, task_id: '' }
              },
            },
          },
          tasks: { get: () => ({ tasks: [] }) },
          marketplace: {
            pkg: {
              get: () =>
                zGetWorkspacesCurrentPluginMarketplacePkgResponse.parse({
                  manifest: createPluginEntity().declaration,
                }),
            },
          },
        },
      },
    },
  },
})

async function renderPanel(
  keywords = '',
  tagFilterValue: string[] = [],
  belowFold = false,
  permissionKeys: string[] = [],
) {
  const containerRef = createRef<HTMLDivElement>()
  const { wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: permissionKeys,
    accountProfileMeta: { currentVersion: '1.0.0' },
    systemFeatures: { rbac_enabled: true },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const screen = await render(
    <Providers>
      <UrlState>
        <div
          ref={containerRef}
          role="region"
          aria-label="Tools"
          style={{ position: 'relative', height: 400, overflowY: 'auto' }}
        >
          {belowFold && <div style={{ height: 1000 }}>Installed tools</div>}
          <BuiltinMarketplacePanel
            marketplace={marketplaceLinks}
            containerRef={containerRef}
            contentInset="default"
            keywords={keywords}
            tagFilterValue={tagFilterValue}
          />
        </div>
      </UrlState>
    </Providers>,
    { wrapper: createTestNavigation({ url: '/tools' }).NavigationProvider },
  )
  return screen
}

it('keeps the place of the first collection while the catalog loads', async () => {
  const collections = hold(fake.marketplace.collections)
  const screen = await renderPanel()
  const status = screen.getByRole('status', { name: 'common.loading' })
  await expect.element(status).toBeVisible()
  const placeholder = status.element().querySelector('.grid')!.getBoundingClientRect()

  await collections.arrived
  // The catalog API sends collections without a description.
  collections.resolve({ data: { collections: [{ ...collection, description: { en_US: '' } }] } })

  await expect.element(screen.getByText('Weather Tool', { exact: true })).toBeVisible()
  await expect.element(status).not.toBeInTheDocument()
  const card = document
    .querySelector('[data-marketplace-collection] .grid')!
    .firstElementChild!.getBoundingClientRect()
  expect(card.top).toBeCloseTo(placeholder.top, 0)
  expect(card.left).toBeCloseTo(placeholder.left, 0)
})

it('loads marketplace tools when native scrolling reveals the catalog', async () => {
  const screen = await renderPanel('', [], true)
  await expect.element(screen.getByText('Installed tools')).toBeVisible()
  expect(fake.console.workspaces.current.plugin.installedIds.get).not.toHaveBeenCalled()
  expect(fake.marketplace.collections).not.toHaveBeenCalled()
  const tools = screen.getByRole('region', { name: 'Tools' })
  tools.element().scrollTo({ top: tools.element().scrollHeight })
  await expect.element(screen.getByText('Weather Tool', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('Featured tools', { exact: true })).toBeVisible()
})

it.each([
  { keywords: 'weather', tags: [] },
  { keywords: '', tags: ['search'] },
])(
  'loads matching tools without waiting for viewport entry for search=$keywords and tags=$tags',
  async ({ keywords, tags }) => {
    const screen = await renderPanel(keywords, tags, true)
    await expect.element(screen.getByText('Weather Tool', { exact: true })).toBeInTheDocument()
    expect(fake.marketplace.searchAdvanced).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { kind: 'plugins' },
        body: expect.objectContaining({ query: keywords, tags, category: 'tool' }),
      }),
    )
    expect(fake.marketplace.collections).not.toHaveBeenCalled()
  },
)

it('scrolls the catalog into view from the real marketplace arrow', async () => {
  const screen = await renderPanel('', [], true)
  const tools = screen.getByRole('region', { name: 'Tools' })
  // Scroll enough to reach the sticky arrow while the catalog heading is still below the viewport.
  tools.element().scrollTo({ top: 700 })
  const arrow = screen.getByRole('button', { name: 'plugin.marketplace.moreFrom' })
  await arrow.click()
  await expect.element(screen.getByText('Weather Tool', { exact: true })).toBeVisible()
  await expect.poll(() => tools.element().scrollTop).toBeGreaterThan(700)
  const heading = screen.getByText('plugin.marketplace.moreFrom', { exact: true })
  const bounds = tools.element().getBoundingClientRect()
  await expect
    .poll(() => heading.element().getBoundingClientRect().top)
    .toBeGreaterThanOrEqual(bounds.top)
  expect(heading.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(bounds.bottom)
})

it('offers another try when the installed plugins fail to load', async () => {
  fake.console.workspaces.current.plugin.installedIds.get.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Unavailable' })
  })
  const screen = await renderPanel()
  await expect.element(screen.getByRole('alert')).toMatchTextContent('common.errorBoundary.title')
  await screen.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(screen.getByText('Weather Tool', { exact: true })).toBeVisible()
  await expect.element(screen.getByRole('alert')).not.toBeInTheDocument()
})

it.each([
  { catalog: 'collections', keywords: '' },
  { catalog: 'search', keywords: 'weather' },
])('offers another try when the $catalog fails to load', async ({ catalog, keywords }) => {
  const request =
    catalog === 'search' ? fake.marketplace.searchAdvanced : fake.marketplace.collections
  request.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Unavailable' })
  })
  const screen = await renderPanel(keywords)
  await expect.element(screen.getByRole('alert')).toMatchTextContent('common.errorBoundary.title')
  await expect.element(screen.getByText('plugin.marketplace.noPluginFound')).not.toBeInTheDocument()

  await screen.getByRole('button', { name: 'common.operation.retry' }).click()

  await expect.element(screen.getByText('Weather Tool', { exact: true })).toBeVisible()
  await expect.element(screen.getByRole('alert')).not.toBeInTheDocument()
  expect(fake.console.workspaces.current.plugin.installedIds.get).toHaveBeenCalledOnce()
})

it('keeps reporting an installation when the search that follows it fails', async () => {
  let isInstalled = false
  fake.console.workspaces.current.plugin.installedIds.get.mockImplementation(() => ({
    plugin_ids: isInstalled ? [plugin.plugin_id] : [],
  }))
  fake.marketplace.searchAdvanced.mockImplementation(() => {
    if (isInstalled) throw apiError({ status: 500, message: 'Unavailable' })
    return { data: { plugins: [plugin], total: 1 } }
  })
  fake.use(installerApi(() => (isInstalled = true)))
  const screen = await renderPanel('weather', [], false, ['plugin.install'])
  await screen.getByRole('link', { name: 'Weather Tool' }).hover({ position: { x: 20, y: 20 } })
  await screen.getByRole('button', { name: 'plugin.detailPanel.operation.install' }).click()
  await screen
    .getByRole('dialog', { name: 'plugin.installModal.installPlugin' })
    .getByRole('button', { name: 'plugin.installModal.install', exact: true })
    .click()

  await expect
    .element(page.getByText('common.errorBoundary.title', { exact: true }))
    .toBeInTheDocument()
  await expect
    .element(screen.getByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' }))
    .toBeVisible()
})
