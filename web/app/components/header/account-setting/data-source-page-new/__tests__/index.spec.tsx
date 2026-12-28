import type { DatasourceProviderAuthResponse } from '@dify/contracts/api/console/auth/types.gen'
import type { PluginsFromMarketplaceResponse } from '@dify/contracts/marketplace'
import type { consoleClient } from '@/service/console'
import type { marketplaceClient } from '@/service/marketplace'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import {
  zGetWorkspacesCurrentPluginMarketplacePkgResponse,
  zPluginCategoryInstalledPluginResponse,
} from '@dify/contracts/api/console/workspaces/zod.gen'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import ReadmePanel from '@/app/components/plugins/readme-panel'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { ThemeProvider } from '@/features/theme/provider'
import { consoleQuery } from '@/service/console'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createMarketplacePluginFixture, createPluginEntity } from '@/test/fixtures/plugin'
import DataSourcePage from '../index'

const api = vi.hoisted(() => ({
  sources: vi.fn<typeof consoleClient.auth.plugin.datasource.list.get>(),
  installed: vi.fn<typeof consoleClient.workspaces.current.plugin.byCategory.list.get>(),
  installedIds: vi.fn<typeof consoleClient.workspaces.current.plugin.installedIds.get>(),
  install: vi.fn<typeof consoleClient.workspaces.current.plugin.install.marketplace.post>(),
  uninstall: vi.fn<typeof consoleClient.workspaces.current.plugin.uninstall.post>(),
  readme: vi.fn<typeof consoleClient.workspaces.current.plugin.readme.get>(),
  collection: vi.fn<typeof marketplaceClient.collectionPlugins>(),
  search: vi.fn<(input: { body?: unknown }) => Promise<{ data: PluginsFromMarketplaceResponse }>>(),
}))
vi.mock('@/app/components/base/amplitude/utils', () => ({ trackEvent: vi.fn() }))
vi.mock('@/service/marketplace', async (importOriginal) => {
  const { withMarketplaceResponses } = await import('@/test/marketplace-service')
  return withMarketplaceResponses(await importOriginal(), {
    collectionPlugins: api.collection,
    searchAdvanced: api.search,
  })
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.uninstall.post': api.uninstall,
      'workspaces.current.plugin.install.marketplace.post': api.install,
      'workspaces.current.plugin.marketplace.pkg.get': async () =>
        zGetWorkspacesCurrentPluginMarketplacePkgResponse.parse({
          manifest: createPluginEntity().declaration,
        }),
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
      'auth.plugin.datasource.list.get': api.sources,
      'workspaces.current.plugin.readme.get': api.readme,
      'workspaces.current.plugin.byCategory.list.get': api.installed,
      'workspaces.current.plugin.installedIds.get': api.installedIds,
      'workspaces.current.plugin.list.latestVersions.post': async () => ({ versions: {} }),
      'workspaces.current.plugin.list.installations.ids.post': async () => ({ plugins: [] }),
      'workspaces.current.plugin.permission.fetch.get': async () => ({
        install_permission: 'everyone',
        debug_permission: 'everyone',
      }),
      'workspaces.current.plugin.autoUpgrade.fetch.get': async () => ({
        category: 'datasource',
        auto_upgrade: {
          strategy_setting: 'disabled',
          upgrade_mode: 'all',
          upgrade_time_of_day: 0,
          include_plugins: [],
          exclude_plugins: [],
        },
      }),
    }),
  }
})

const providers = ['Dify', 'Partner'].map((name, index) => ({
  author: name,
  provider: name.toLowerCase(),
  plugin_id: `plugin-${index + 1}`,
  plugin_unique_identifier: `plugin-${index + 1}:1.0.0@test`,
  icon: 'icon.svg',
  name: `${name} Source`,
  label: { en_US: `${name} Source` },
  description: { en_US: `${name} Description` },
  credential_schema: [],
  oauth_schema: null,
  credentials_list: [],
})) satisfies DatasourceProviderAuthResponse[]
const installedPlugin = zPluginCategoryInstalledPluginResponse.parse({
  ...createPluginEntity(),
  name: 'datasource-plugin',
  installation_id: 'plugin-entity-id',
  plugin_id: 'plugin-1',
  plugin_unique_identifier: providers[0]!.plugin_unique_identifier,
  declaration: {
    ...createPluginEntity().declaration,
    category: 'datasource',
    label: { en_US: 'Dify Source' },
  },
})
const recommendation = createMarketplacePluginFixture({
  plugin_id: 'recommendation',
  name: 'recommendation',
  label: { 'en-US': 'Recommended Source' },
  category: PluginCategoryEnum.datasource,
})
const collectionResult = { data: { plugins: [recommendation] } }
beforeEach(() => {
  api.sources.mockReset().mockResolvedValue({ result: providers })
  api.installed.mockReset().mockResolvedValue({ plugins: [], has_more: false, builtin_tools: [] })
  api.installedIds.mockReset().mockResolvedValue({ plugin_ids: ['plugin-1', 'plugin-2'] })
  api.install.mockReset().mockResolvedValue({ all_installed: true, task_id: '' })
  api.uninstall.mockReset().mockResolvedValue({ success: true })
  api.readme.mockReset().mockResolvedValue({ readme: '# Datasource setup guide' })
  api.collection.mockReset().mockResolvedValue(collectionResult)
  api.search.mockReset().mockResolvedValue({ data: { plugins: [recommendation], total: 1 } })
})
afterEach(() => act(() => toast.dismiss()))

function setup(options: ConsoleQueryTestOptions = {}) {
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  renderWithConsoleQuery(
    <ThemeProvider defaultPreference="light">
      <NuqsTestingAdapter>
        <DataSourcePage
          layout={({ body, toolbar }) => (
            <>
              {toolbar}
              {body}
            </>
          )}
        />
        <ReadmePanel />
        <AppToaster />
      </NuqsTestingAdapter>
    </ThemeProvider>,
    {
      queryClient,
      workspacePermissionKeys: [
        'plugin.plugin_preferences',
        'plugin.install',
        'plugin.delete',
        'credential.use',
      ],
      systemFeatures: { enable_marketplace: false, rbac_enabled: true },
      ...options,
    },
  )
  return { queryClient, user: userEvent.setup() }
}
const marketplaceToggle = () =>
  screen.getByRole('button', { name: 'modelProvider.modelProvider.installDataSource' })

async function renderEmptyDataSourcePage(enableMarketplace: boolean) {
  api.sources.mockResolvedValue({ result: [] })
  const { user } = setup({ systemFeatures: { enable_marketplace: enableMarketplace } })
  expect(await screen.findByText('common.dataSourcePage.installFirst')).toBeInTheDocument()
  expect(screen.getByRole('searchbox')).toBeInTheDocument()
  return user
}

async function expectAutoUpdateDialogOpens(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: /plugin.autoUpdate.autoUpdate/ }))
  expect(
    await screen.findByRole('dialog', { name: 'plugin.autoUpdate.autoUpdateSettings' }),
  ).toBeInTheDocument()
}

it('shows empty-state guidance without marketplace recommendations when disabled', async () => {
  const user = await renderEmptyDataSourcePage(false)
  expect(
    screen.queryByRole('button', { name: 'modelProvider.modelProvider.installDataSource' }),
  ).not.toBeInTheDocument()
  expect(api.search).not.toHaveBeenCalled()
  await expectAutoUpdateDialogOpens(user)
})

it('shows empty-state guidance and marketplace recommendations when enabled', async () => {
  const user = await renderEmptyDataSourcePage(true)
  expect(await screen.findByText('Recommended Source')).toBeInTheDocument()
  const link = screen.getByRole('link', {
    name: 'plugin.marketplace.difyMarketplace common.operation.opensInNewTab',
  })
  const url = new URL(link.getAttribute('href')!, window.location.href)
  expect(url.pathname).toBe('/plugins/datasource')
  expect(link).toHaveAttribute('target', '_blank')
  await expectAutoUpdateDialogOpens(user)
})

it('replaces the initial loading state with actual datasource cards', async () => {
  const response = createDeferred<Awaited<ReturnType<typeof api.sources>>>()
  api.sources.mockReturnValueOnce(response.promise)
  setup()
  expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
  expect(screen.queryByText('common.dataSourcePage.installFirst')).not.toBeInTheDocument()
  await act(async () => response.resolve({ result: providers }))
  expect(await screen.findByRole('heading', { name: 'Dify Source' })).toBeInTheDocument()
  expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
})

it('offers a retry instead of the not set up state when the data sources fail', async () => {
  api.sources.mockRejectedValueOnce(new Error('Unavailable'))
  const { user } = setup()
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(screen.queryByText('common.dataSourcePage.installFirst')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

  expect(await screen.findByRole('heading', { name: 'Dify Source' })).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('shows the marketplace once the data sources have settled, so that they do not push it down', async () => {
  const sources = createDeferred<Awaited<ReturnType<typeof api.sources>>>()
  api.sources.mockReturnValueOnce(sources.promise)
  setup({ systemFeatures: { enable_marketplace: true } })
  expect(await screen.findByRole('status', { name: 'common.loading' })).toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'modelProvider.modelProvider.installDataSource' }),
  ).not.toBeInTheDocument()

  await act(async () => sources.resolve({ result: [] }))

  expect(
    await screen.findByRole('button', { name: 'modelProvider.modelProvider.installDataSource' }),
  ).toBeInTheDocument()
})

it('requests the catalog without waiting for the installed plugins and offers nothing until they are known', async () => {
  const installedIds = createDeferred<Awaited<ReturnType<typeof api.installedIds>>>()
  api.installedIds.mockReturnValueOnce(installedIds.promise)
  api.collection.mockResolvedValue({
    data: {
      plugins: [
        createMarketplacePluginFixture({
          plugin_id: 'plugin-1',
          label: { 'en-US': 'Already Installed' },
        }),
      ],
    },
  })
  setup({ systemFeatures: { enable_marketplace: true } })
  await waitFor(() => expect(api.search).toHaveBeenCalledOnce())
  await act(async () => {})
  expect(screen.queryByText('Recommended Source')).not.toBeInTheDocument()

  await act(async () => installedIds.resolve({ plugin_ids: ['plugin-1'] }))

  expect(await screen.findByText('Recommended Source')).toBeInTheDocument()
  expect(screen.queryByText('Already Installed')).not.toBeInTheDocument()
})

it.each([
  ['the installed plugins', api.installedIds],
  ['the catalog', api.search],
])('offers a retry instead of recommendations when %s fail to load', async (_name, request) => {
  api.collection.mockResolvedValue({ data: { plugins: [] } })
  request.mockRejectedValueOnce(new Error('Unavailable'))
  const { user } = setup({ systemFeatures: { enable_marketplace: true } })
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(screen.queryByText('Recommended Source')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

  expect(await screen.findByText('Recommended Source')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('filters installed sources, announces result counts, and restores them when search clears', async () => {
  const { user } = setup()
  await screen.findByRole('heading', { name: 'Dify Source' })
  const search = screen.getByRole('searchbox')
  await user.type(search, 'partner')
  expect(screen.queryByRole('heading', { name: 'Dify Source' })).not.toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Partner Source' })).toBeInTheDocument()
  expect(screen.getByRole('status')).toHaveTextContent(
    'plugin.category.datasources: plugin.marketplace.pluginsResult:{"num":1}',
  )
  await user.clear(search)
  await user.type(search, 'missing')
  expect(screen.getByRole('status')).toHaveTextContent(
    'plugin.category.datasources: plugin.marketplace.pluginsResult:{"num":0}',
  )
  await user.clear(search)
  expect(screen.getByRole('heading', { name: 'Dify Source' })).toBeInTheDocument()
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
})

it('combines recommendations without installed plugins or duplicates and sends datasource searches to the marketplace', async () => {
  api.search.mockResolvedValue({
    data: {
      plugins: [
        recommendation,
        createMarketplacePluginFixture({
          type: 'bundle',
          plugin_id: 'bundle',
          name: 'bundle',
          label: { 'en-US': 'Plugin Bundle' },
        }),
      ],
      total: 2,
    },
  })
  api.collection.mockResolvedValue({
    data: {
      plugins: [
        createMarketplacePluginFixture({
          plugin_id: 'plugin-1',
          label: { 'en-US': 'Already Installed' },
        }),
        recommendation,
      ],
    },
  })
  const { user } = setup({ systemFeatures: { enable_marketplace: true } })
  expect(await screen.findByText('Recommended Source')).toBeInTheDocument()
  expect(screen.getAllByText('Recommended Source')).toHaveLength(1)
  expect(screen.queryByText('Already Installed')).not.toBeInTheDocument()
  expect(screen.queryByText('Plugin Bundle')).not.toBeInTheDocument()
  await waitFor(() =>
    expect(api.search).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          query: '',
          category: 'datasource',
          page_size: 1000,
        }),
      }),
      expect.anything(),
    ),
  )
  expect(api.search.mock.calls[0]![0].body).toMatchObject({ exclude: undefined })
  await user.type(screen.getByRole('searchbox'), 'partner')
  await waitFor(() =>
    expect(api.search).toHaveBeenLastCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          query: 'partner',
          category: 'datasource',
          exclude: ['plugin-1', 'plugin-2'],
        }),
      }),
      expect.anything(),
    ),
  )
  expect(
    screen
      .getAllByRole('status')
      .some(
        (status) =>
          status.textContent ===
          'modelProvider.modelProvider.installDataSource: plugin.marketplace.pluginsResult:{"num":1}',
      ),
  ).toBe(true)
  await user.click(marketplaceToggle())
  expect(marketplaceToggle()).toHaveAttribute('aria-expanded', 'false')
  expect(screen.queryByText('Recommended Source')).not.toBeInTheDocument()
  await user.click(marketplaceToggle())
  expect(screen.getByText('Recommended Source')).toBeInTheDocument()
})

it('keeps reporting an installation when the search that follows it fails', async () => {
  const { user } = setup({ systemFeatures: { enable_marketplace: true, rbac_enabled: true } })
  await screen.findByRole('article', { name: 'Recommended Source' })
  await user.type(screen.getByRole('searchbox'), 'recommended')
  await waitFor(() =>
    expect(api.search).toHaveBeenLastCalledWith(
      expect.objectContaining({ body: expect.objectContaining({ query: 'recommended' }) }),
      expect.anything(),
    ),
  )
  await user.click(
    await screen.findByRole('button', {
      name: 'plugin.detailPanel.operation.install Recommended Source',
    }),
  )
  api.installedIds.mockResolvedValue({ plugin_ids: ['recommendation'] })
  api.search.mockRejectedValue(new Error('Unavailable'))
  const installer = await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' })
  await user.click(within(installer).getByRole('button', { name: 'plugin.installModal.install' }))

  expect(await screen.findByText('common.errorBoundary.title')).toBeInTheDocument()
  expect(
    screen.getByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' }),
  ).toBeVisible()
})

it.each(['collection', 'search'] as const)(
  'keeps recommendations loading until the %s request completes and hides loading when collapsed',
  async (boundary) => {
    const response = createDeferred<{
      data: { plugins: (typeof recommendation)[]; total: number }
    }>()
    if (boundary === 'collection') api.collection.mockReturnValueOnce(response.promise)
    else api.search.mockReturnValueOnce(response.promise)
    const { user } = setup({ systemFeatures: { enable_marketplace: true } })
    await screen.findByRole('heading', { name: 'Dify Source' })
    expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
    await user.click(marketplaceToggle())
    expect(screen.queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
    await act(async () => response.resolve({ data: { plugins: [recommendation], total: 1 } }))
    await user.click(marketplaceToggle())
    expect(await screen.findByText('Recommended Source')).toBeInTheDocument()
  },
)

it('refreshes installed sources and the pipeline catalog after removing a plugin from its real menu', async () => {
  api.installed.mockResolvedValue({
    plugins: [installedPlugin],
    has_more: false,
    builtin_tools: [],
  })
  const { user, queryClient } = setup()
  await user.click(
    await screen.findByRole('button', {
      name: 'common.operation.moreActionsFor:{"name":"Dify Source"}',
    }),
  )
  await user.click(
    await screen.findByRole('menuitem', { name: 'plugin.detailPanel.operation.remove' }),
  )
  const dialog = await screen.findByRole('alertdialog', { name: 'plugin.action.delete' })
  const catalogKey = consoleQuery.rag.pipelines.datasourcePlugins.get.queryKey()
  queryClient.setQueryData(catalogKey, [])
  api.uninstall.mockImplementationOnce(async () => {
    api.sources.mockResolvedValue({ result: [providers[1]!] })
    api.installed.mockResolvedValue({ plugins: [], has_more: false, builtin_tools: [] })
    return { success: true }
  })
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))
  await waitFor(() =>
    expect(api.uninstall).toHaveBeenCalledExactlyOnceWith({
      body: { plugin_installation_id: installedPlugin.id, preserve_credentials: false },
    }),
  )
  await waitFor(() =>
    expect(screen.queryByRole('heading', { name: 'Dify Source' })).not.toBeInTheDocument(),
  )
  expect(screen.getByRole('heading', { name: 'Partner Source' })).toBeInTheDocument()
  expect(queryClient.getQueryState(catalogKey)?.isInvalidated).toBe(true)
  expect(api.installed).toHaveBeenLastCalledWith({
    params: { category: 'datasource' },
    query: { page: 1, page_size: 100 },
  })
})

it('identifies the installed version and opens that plugin documentation from the card menu', async () => {
  api.installed.mockResolvedValue({
    plugins: [installedPlugin],
    has_more: false,
    builtin_tools: [],
  })
  const { user } = setup()
  expect(
    await screen.findByRole('button', {
      name: 'plugin.detailPanel.switchVersion Dify Source 1.0.0',
    }),
  ).toBeInTheDocument()
  await user.click(
    screen.getByRole('button', { name: 'common.operation.moreActionsFor:{"name":"Dify Source"}' }),
  )
  await user.click(
    await screen.findByRole('menuitem', { name: 'plugin.detailPanel.operation.viewReadme' }),
  )
  expect(await screen.findByRole('heading', { name: 'Datasource setup guide' })).toBeInTheDocument()
  expect(api.readme).toHaveBeenCalledWith({
    query: {
      plugin_unique_identifier: installedPlugin.plugin_unique_identifier,
      language: 'en_US',
    },
  })
  await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() =>
    expect(
      screen.queryByRole('heading', { name: 'Datasource setup guide' }),
    ).not.toBeInTheDocument(),
  )
})
