import type { MarketplaceCollection } from '@dify/contracts/marketplace'
import type { ComponentProps } from 'react'
import type { TestNavigation } from '@/test/navigation'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { marketplaceLinks } from '@/features/marketplace/links'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { createMarketplacePluginFixture } from '@/test/fixtures/plugin'
import { createTestNavigation } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Marketplace from '../index'

let navigation: TestNavigation
async function renderMarketplaceOwner(ui: React.ReactElement, canInstall = true) {
  const { wrapper: Providers } = createConsoleQueryWrapper({
    workspacePermissionKeys: canInstall ? ['plugin.install'] : [],
    systemFeatures: { rbac_enabled: true },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper()
  navigation = createTestNavigation({ url: '/tools' })
  return render(
    <Providers>
      <UrlState>{ui}</UrlState>
    </Providers>,
    { wrapper: navigation.NavigationProvider },
  )
}

beforeEach(async () => {
  onTestFinished(
    installFakeApi({
      console: {
        workspaces: {
          current: {
            plugin: {
              permission: {
                fetch: {
                  get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
                },
              },
              list: { installations: { ids: { post: () => ({ plugins: [] }) } } },
            },
          },
        },
      },
    }),
  )
  await page.viewport(1280, 800)
})

type Props = ComponentProps<typeof Marketplace>
const plugin = createMarketplacePluginFixture({ label: { en_US: 'Search Tool' }, tags: [] })
const collection: MarketplaceCollection = {
  name: 'featured',
  label: { en_US: 'Featured tools' },
  description: { en_US: 'Recommended tools' },
  rule: '',
  created_at: '',
  updated_at: '',
  searchable: true,
  search_params: { query: 'featured tools', sort_by: 'install_count', sort_order: 'DESC' },
}
const context = (
  overrides: Partial<Props['marketplaceContext']> = {},
): Props['marketplaceContext'] => ({
  isLoading: false,
  isLoadingError: false,
  retry: () => {},
  marketplaceCollections: [],
  marketplaceCollectionPluginsMap: {},
  plugins: [plugin],
  handleScroll: () => {},
  page: 1,
  ...overrides,
})
function renderMarketplace(props: Partial<Props> = {}, canInstall = true) {
  return renderMarketplaceOwner(
    <Marketplace
      marketplace={marketplaceLinks}
      searchPluginText=""
      filterPluginTags={[]}
      isMarketplaceArrowVisible={false}
      showMarketplacePanel={() => {}}
      marketplaceContext={context()}
      {...props}
    />,
    canInstall,
  )
}
it('keeps the tool visible and allows installation with plugin.install permission', async () => {
  const screen = await renderMarketplace({}, true)
  await expect.element(screen.getByText('Search Tool', { exact: true })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'plugin.detailPanel.operation.install' }))
    .toBeEnabled()
})

it('keeps the tool visible while hiding installation without plugin.install permission', async () => {
  const screen = await renderMarketplace({}, false)
  await expect.element(screen.getByText('Search Tool', { exact: true })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'plugin.detailPanel.operation.install' }))
    .not.toBeInTheDocument()
})
it('opens the caller panel and exposes a marketplace link with the current filters', async () => {
  function Caller() {
    const [open, setOpen] = useState(false)
    return (
      <>
        {open && <section aria-label="Marketplace panel">Expanded marketplace</section>}
        <Marketplace
          marketplace={marketplaceLinks}
          searchPluginText="vector"
          filterPluginTags={['tag-a', 'tag-b']}
          isMarketplaceArrowVisible
          showMarketplacePanel={() => setOpen(true)}
          marketplaceContext={context()}
        />
      </>
    )
  }
  const screen = await renderMarketplaceOwner(<Caller />)
  await userEvent.click(screen.getByRole('button', { name: 'plugin.marketplace.moreFrom' }))
  await expect.element(screen.getByRole('region', { name: 'Marketplace panel' })).toBeVisible()
  const link = screen.getByRole('link', {
    name: 'plugin.marketplace.difyMarketplace common.operation.opensInNewTab',
  })
  const url = new URL(link.element().getAttribute('href')!, window.location.origin)
  expect(url.searchParams.get('q')).toBe('vector')
  expect(url.searchParams.get('tags')).toBe('tag-a,tag-b')
  expect(url.searchParams.get('language')).toBe('en-US')
})
it('navigates to the collection search with its filters', async () => {
  const screen = await renderMarketplace({
    marketplaceContext: context({
      plugins: undefined,
      marketplaceCollections: [collection],
      marketplaceCollectionPluginsMap: { featured: [plugin] },
    }),
  })
  await userEvent.click(screen.getByRole('button', { name: 'plugin.marketplace.viewMore' }))
  expect(navigation.router.push).toHaveBeenCalledWith(
    '/marketplace?category=tool&q=featured+tools&sort_by=install_count&sort_order=DESC',
  )
})
