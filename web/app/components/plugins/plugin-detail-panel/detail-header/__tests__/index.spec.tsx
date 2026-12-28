import type { PluginVersionsResponse } from '@dify/contracts/marketplace'
import type { ComponentProps, ReactElement } from 'react'
import type { consoleClient } from '@/service/console'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import {
  zPluginDecodeResponse,
  zPluginEntity,
} from '@dify/contracts/api/console/workspaces/zod.gen'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PluginSource } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleQuery } from '@/service/console'
import { normalizeInstalledPluginDetail } from '@/service/use-plugins'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createPluginEntity } from '@/test/fixtures/plugin'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import DetailHeader from '../index'

const api = vi.hoisted(() => ({
  releases: vi.fn<typeof fetch>(),
  uninstall: vi.fn<typeof consoleClient.workspaces.current.plugin.uninstall.post>(),
  versions: vi.fn<() => Promise<PluginVersionsResponse>>(),
  autoUpgrade: vi.fn<typeof consoleClient.workspaces.current.plugin.autoUpgrade.fetch.get>(),
  upload: vi.fn<typeof consoleClient.workspaces.current.plugin.upload.github.post>(),
  upgrade: vi.fn<typeof consoleClient.workspaces.current.plugin.upgrade.github.post>(),
  marketplaceUpgrade:
    vi.fn<typeof consoleClient.workspaces.current.plugin.upgrade.marketplace.post>(),
  models: vi.fn<typeof consoleClient.workspaces.current.models.modelTypes.byModelType.get>(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.uninstall.post': api.uninstall,
      'workspaces.current.plugin.upgrade.marketplace.post': api.marketplaceUpgrade,
      'workspaces.current.models.modelTypes.byModelType.get': api.models,
      'workspaces.current.modelProviders.summary.get': async () => ({ data: [], plugins: {} }),
      'workspaces.current.plugin.list.installations.ids.post': async () => ({ plugins: [] }),
      'workspaces.current.plugin.permission.fetch.get': async () => ({
        install_permission: 'everyone',
        debug_permission: 'everyone',
      }),
      'workspaces.current.plugin.autoUpgrade.fetch.get': api.autoUpgrade,
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.upload.github.post': api.upload,
      'workspaces.current.plugin.upgrade.github.post': api.upgrade,
      'workspaces.current.plugin.upgrade.marketplace.post': api.marketplaceUpgrade,
    }),
  }
})

vi.mock('@/service/marketplace', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/marketplace')>()
  const { createTanstackQueryUtils } = await import('@orpc/tanstack-query')
  return {
    ...actual,
    marketplaceQuery: createTanstackQueryUtils(
      {
        ...actual.marketplaceClient,
        pluginVersions: api.versions,
      },
      { path: ['marketplace'] },
    ),
  }
})

const autoUpgrade = {
  strategy_setting: 'disabled',
  upgrade_mode: 'all',
  upgrade_time_of_day: 0,
  include_plugins: [],
  exclude_plugins: [],
} as const

const installed = zPluginEntity.parse({
  ...createPluginEntity(),
  installation_id: 'plugin-entity-id',
  name: 'plugin-entity',
})
const manifest = { ...installed.declaration, category: 'model', version: '2.0.0', tags: [] }
const detail = normalizeInstalledPluginDetail(
  zPluginEntity.parse({
    ...installed,
    source: 'github',
    declaration: { ...installed.declaration, category: 'model' },
    meta: { repo: 'owner/repo', version: 'v1.0.0', package: 'plugin.difypkg' },
  }),
)
const uploadedPackage = zPluginDecodeResponse.parse({
  unique_identifier: 'langgenius/plugin-entity:2.0.0@test',
  manifest,
})
const releases = [
  {
    tag: 'v2.0.0',
    assets: [
      { downloadUrl: 'https://github.com/owner/repo/releases/download/v2.0.0/plugin.difypkg' },
    ],
  },
]
let queryClient: ReturnType<typeof createConsoleQueryClient>
const allPluginKeys = ['plugin.install', 'plugin.model_config', 'plugin.delete']
const render = createNuqsTestRenderer(
  (ui: ReactElement, enableMarketplace: boolean = true, options: ConsoleQueryTestOptions = {}) => {
    queryClient = createConsoleQueryClient()
    seedModelProviderQueries(queryClient)
    return renderWithConsoleQuery(ui, {
      queryClient,
      features: { plugin_github_install_enabled: true },
      systemFeatures: { enable_marketplace: enableMarketplace },
      workspacePermissionKeys: allPluginKeys,
      ...options,
    })
  },
)
function setup(
  props: Partial<ComponentProps<typeof DetailHeader>> = {},
  enableMarketplace = true,
  options: ConsoleQueryTestOptions = {},
) {
  const onUpdate = vi.fn<() => void | Promise<void>>()
  const { unmount } = render(
    <>
      <DetailHeader detail={detail} onUpdate={onUpdate} {...props} />
      <AppToaster timeout={0} />
    </>,
    enableMarketplace,
    options,
  )
  return { user: userEvent.setup(), onUpdate, unmount }
}
beforeEach(() => {
  api.releases.mockReset().mockImplementation(async (url) => {
    if (url !== 'https://ungh.cc/repos/owner/repo/releases')
      throw new Error(`Unexpected request: ${url instanceof Request ? url.url : url}`)
    return Response.json({ releases })
  })
  vi.stubGlobal('fetch', api.releases)
  api.uninstall.mockReset().mockResolvedValue({ success: true })
  api.upload.mockReset().mockResolvedValue(uploadedPackage)
  api.upgrade.mockReset().mockResolvedValue({ all_installed: true, task_id: '' })
  api.marketplaceUpgrade.mockReset().mockResolvedValue({ all_installed: true, task_id: '' })
  api.models.mockReset().mockResolvedValue({ data: [] })
  api.autoUpgrade.mockReset().mockResolvedValue({
    category: 'model',
    auto_upgrade: { ...autoUpgrade, include_plugins: [], exclude_plugins: [] },
  })
  api.versions.mockReset().mockResolvedValue({
    data: {
      versions: ['2.0.0', '1.0.0', '0.5.0'].map((version) => ({
        plugin_org: 'langgenius',
        plugin_name: 'plugin-entity',
        version,
        file_name: 'plugin.difypkg',
        checksum: version,
        created_at: '2026-06-01T00:00:00Z',
        unique_identifier: `langgenius/plugin-entity:${version}@test`,
      })),
    },
  })
})
afterEach(() => {
  vi.unstubAllGlobals()
  act(() => toast.dismiss())
})

it('updates the selected GitHub package, refreshes model catalogs, and keeps the modal pending until its consumer finishes', async () => {
  const refresh = createDeferred<void>()
  const onUpdate = vi.fn(() => refresh.promise)
  const { user } = setup({ onUpdate })
  await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.operation.update' }))
  const dialog = await screen.findByRole('dialog', {
    name: 'plugin.installFromGitHub.updatePlugin',
  })
  await user.click(
    within(dialog).getByRole('combobox', { name: 'plugin.installFromGitHub.selectVersion' }),
  )
  await user.click(await screen.findByRole('option', { name: 'v2.0.0' }))
  await user.click(
    within(dialog).getByRole('combobox', { name: 'plugin.installFromGitHub.selectPackage' }),
  )
  await user.click(await screen.findByRole('option', { name: 'plugin.difypkg' }))
  await user.click(within(dialog).getByRole('button', { name: 'plugin.installModal.next' }))
  await user.click(
    await within(dialog).findByRole('button', { name: 'plugin.installModal.install' }),
  )
  await waitFor(() => expect(onUpdate).toHaveBeenCalledOnce())
  expect(api.releases).toHaveBeenCalledExactlyOnceWith('https://ungh.cc/repos/owner/repo/releases')
  expect(api.upload).toHaveBeenCalledWith({
    body: { repo: 'owner/repo', version: 'v2.0.0', package: 'plugin.difypkg' },
  })
  expect(api.upgrade).toHaveBeenCalledWith({
    body: {
      repo: 'owner/repo',
      version: 'v2.0.0',
      package: 'plugin.difypkg',
      original_plugin_unique_identifier: detail.plugin_unique_identifier,
      new_plugin_unique_identifier: uploadedPackage.unique_identifier,
    },
  })
  expect(
    within(dialog).getByRole('button', { name: 'plugin.installModal.installing' }),
  ).toHaveAttribute('aria-disabled', 'true')
  expect(dialog).toBeInTheDocument()
  // No model picker is on screen, so the model catalog is marked stale instead of refetched.
  await waitFor(() =>
    expect(
      queryClient.getQueryState(
        consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
          input: { params: { model_type: 'llm' } },
        }),
      )?.isInvalidated,
    ).toBe(true),
  )
  await act(async () => refresh.resolve())
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
  expect(
    screen.getByRole('button', { name: 'plugin.detailPanel.operation.update' }),
  ).toBeInTheDocument()
})

it.each([{ availableReleases: [] }, { availableReleases: [{ tag: 'v1.0.0', assets: [] }] }])(
  'keeps the installed plugin usable when GitHub has no newer release: %j',
  async ({ availableReleases }) => {
    api.releases.mockResolvedValueOnce(Response.json({ releases: availableReleases }))
    const { user, onUpdate } = setup()
    await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.operation.update' }))
    if (availableReleases.length) await screen.findByText('No new version available')
    expect(
      screen.queryByRole('dialog', { name: 'plugin.installFromGitHub.updatePlugin' }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'plugin.detailPanel.operation.update' }),
    ).toBeEnabled()
    expect(api.upload).not.toHaveBeenCalled()
    expect(api.upgrade).not.toHaveBeenCalled()
    expect(onUpdate).not.toHaveBeenCalled()
  },
)

it('keeps marketplace confirmation open until the updated plugin list is available', async () => {
  const refresh = createDeferred<void>()
  const onUpdate = vi.fn(() => refresh.promise)
  const { user } = setup({
    onUpdate,
    detail: {
      ...detail,
      source: PluginSource.marketplace,
      latest_version: '2.0.0',
      latest_unique_identifier: uploadedPackage.unique_identifier,
    },
  })
  await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.operation.update' }))
  const dialog = await screen.findByRole('dialog', { name: 'plugin.upgrade.title' })
  await user.click(within(dialog).getByRole('button', { name: 'plugin.upgrade.upgrade' }))
  await waitFor(() => expect(onUpdate).toHaveBeenCalledOnce())
  expect(dialog).toBeInTheDocument()
  await act(async () => refresh.resolve())
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
})

it.each([
  { strategy: 'disabled', mode: 'all', listed: false, warning: false },
  { strategy: 'latest', mode: 'all', listed: false, warning: true },
  { strategy: 'latest', mode: 'partial', listed: true, warning: true },
  { strategy: 'latest', mode: 'partial', listed: false, warning: false },
  { strategy: 'latest', mode: 'exclude', listed: true, warning: false },
  { strategy: 'latest', mode: 'exclude', listed: false, warning: true },
] as const)(
  'warns before downgrading only when this plugin is eligible for automatic updates: %j',
  async ({ strategy, mode, listed, warning }) => {
    api.autoUpgrade.mockResolvedValue({
      category: 'model',
      auto_upgrade: {
        ...autoUpgrade,
        strategy_setting: strategy,
        upgrade_mode: mode,
        include_plugins: listed ? [detail.plugin_id] : ['other-plugin'],
        exclude_plugins: listed ? [detail.plugin_id] : ['other-plugin'],
      },
    })
    const { user } = setup({ detail: { ...detail, source: PluginSource.marketplace } })
    await user.click(screen.getByRole('button', { name: '1.0.0' }))
    await user.click(await screen.findByRole('menuitem', { name: /^0\.5\.0/ }))
    const dialog = await screen.findByRole(warning ? 'alertdialog' : 'dialog', {
      name: warning ? 'plugin.autoUpdate.pluginDowngradeWarning.title' : 'plugin.upgrade.title',
    })
    expect(
      within(dialog).getByRole('button', {
        name: warning
          ? 'plugin.autoUpdate.pluginDowngradeWarning.exclude'
          : 'plugin.upgrade.upgrade',
      }),
    ).toBeInTheDocument()
    await user.click(
      within(dialog).getByRole('button', {
        name: warning ? 'app.newApp.Cancel' : 'common.operation.cancel',
      }),
    )
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(api.marketplaceUpgrade).not.toHaveBeenCalled()
  },
)

it('does not offer version switching when Marketplace is disabled', () => {
  setup({ detail: { ...detail, source: PluginSource.marketplace } }, false)

  expect(screen.getByRole('button', { name: '1.0.0' })).toBeDisabled()
})

it('uses the newly selected target after cancelling a downgrade', async () => {
  api.autoUpgrade.mockResolvedValue({
    category: 'model',
    auto_upgrade: {
      ...autoUpgrade,
      strategy_setting: 'latest',
      include_plugins: [],
      exclude_plugins: [],
    },
  })
  const { user } = setup({ detail: { ...detail, source: PluginSource.marketplace } })
  await user.click(screen.getByRole('button', { name: '1.0.0' }))
  await user.click(await screen.findByRole('menuitem', { name: /^0\.5\.0/ }))
  const downgrade = await screen.findByRole('alertdialog', {
    name: 'plugin.autoUpdate.pluginDowngradeWarning.title',
  })
  await user.click(within(downgrade).getByRole('button', { name: 'app.newApp.Cancel' }))
  await waitFor(() => expect(downgrade).not.toBeInTheDocument())
  await user.click(screen.getByRole('button', { name: '1.0.0' }))
  await user.click(await screen.findByRole('menuitem', { name: /^2\.0\.0/ }))
  const upgrade = await screen.findByRole('dialog', { name: 'plugin.upgrade.title' })
  expect(
    within(upgrade).queryByRole('button', {
      name: 'plugin.autoUpdate.pluginDowngradeWarning.exclude',
    }),
  ).not.toBeInTheDocument()
  await user.click(within(upgrade).getByRole('button', { name: 'plugin.upgrade.upgrade' }))
  expect(api.marketplaceUpgrade).toHaveBeenCalledWith({
    body: {
      original_plugin_unique_identifier: detail.plugin_unique_identifier,
      new_plugin_unique_identifier: uploadedPackage.unique_identifier,
    },
  })
  await waitFor(() => expect(upgrade).not.toBeInTheDocument())
})

it('offers an enabled update button for a newer marketplace version', () => {
  setup({ detail: { ...detail, source: PluginSource.marketplace, latest_version: '2.0.0' } })
  expect(screen.getByRole('button', { name: 'plugin.detailPanel.operation.update' })).toBeEnabled()
})

it.each([
  [PluginSource.marketplace, '1.0.0'],
  [PluginSource.marketplace, ''],
  [PluginSource.local, '2.0.0'],
] as const)(
  'omits the update button when source %s and latest version %s are not actionable',
  (source, latest_version) => {
    setup({ detail: { ...detail, source, latest_version } })
    expect(
      screen.queryByRole('button', { name: 'plugin.detailPanel.operation.update' }),
    ).not.toBeInTheDocument()
  },
)

it('opens GitHub repository and package information from the real action menu', async () => {
  const { user } = setup()
  await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.operation.moreActions' }))
  await user.click(
    await screen.findByRole('menuitem', { name: 'plugin.detailPanel.operation.info' }),
  )
  const dialog = await screen.findByRole('dialog', { name: 'plugin.pluginInfoModal.title' })
  expect(within(dialog).getByText('https://github.com/owner/repo')).toBeInTheDocument()
  expect(within(dialog).getByText('1.0.0')).toBeInTheDocument()
  expect(within(dialog).getByText('plugin.difypkg')).toBeInTheDocument()
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
  expect(
    screen.getByRole('button', { name: 'plugin.detailPanel.operation.moreActions' }),
  ).toBeEnabled()
})

it('waits for the automatic update policy before exposing version actions', async () => {
  const policy = createDeferred<Awaited<ReturnType<typeof api.autoUpgrade>>>()
  api.autoUpgrade.mockReturnValueOnce(policy.promise)
  const { user } = setup({ detail: { ...detail, source: PluginSource.marketplace } })
  const trigger = await screen.findByRole('button', { name: '1.0.0' })
  await user.click(trigger)
  await waitFor(() => expect(api.versions).toHaveBeenCalledOnce())
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  await act(async () =>
    policy.resolve({
      category: 'model',
      auto_upgrade: {
        ...autoUpgrade,
        include_plugins: [],
        exclude_plugins: [],
        strategy_setting: 'latest',
      },
    }),
  )
  await user.click(await screen.findByRole('menuitem', { name: /^0\.5\.0/ }))
  expect(
    await screen.findByRole('alertdialog', {
      name: 'plugin.autoUpdate.pluginDowngradeWarning.title',
    }),
  ).toHaveAccessibleDescription('plugin.autoUpdate.pluginDowngradeWarning.description')
})

it('restores the removal confirmation after a failed request and permits retry', async () => {
  const removal = createDeferred<Awaited<ReturnType<typeof api.uninstall>>>()
  api.uninstall.mockReturnValueOnce(removal.promise)
  const { user, onUpdate } = setup()
  await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.operation.moreActions' }))
  await user.click(
    await screen.findByRole('menuitem', { name: 'plugin.detailPanel.operation.remove' }),
  )
  const dialog = await screen.findByRole('alertdialog', { name: 'plugin.action.delete' })
  const confirm = within(dialog).getByRole('button', { name: 'common.operation.confirm' })
  await user.click(confirm)
  await user.keyboard('{Escape}')
  expect(dialog).toBeInTheDocument()
  await act(async () => removal.reject(new Error('Removal failed')))
  await waitFor(() => expect(confirm).not.toHaveAttribute('aria-disabled'))
  expect(onUpdate).not.toHaveBeenCalled()
  await user.click(confirm)
  await waitFor(() => expect(onUpdate).toHaveBeenCalledExactlyOnceWith(true))
  await waitFor(() => expect(dialog).not.toBeInTheDocument())
  expect(api.uninstall).toHaveBeenCalledTimes(2)
})

const outdatedMarketplacePlugin = {
  ...detail,
  source: PluginSource.marketplace,
  latest_version: '2.0.0',
  latest_unique_identifier: 'langgenius/plugin-entity:2.0.0@test',
}
const updateButton = () =>
  screen.queryByRole('button', { name: 'plugin.detailPanel.operation.update' })

it.each([true, false])(
  'offers updates only to members who may update, with the README view %s',
  (isReadmeView) => {
    const props = { detail: outdatedMarketplacePlugin, isReadmeView }
    const adminsOnly = { install_permission: 'admins', debug_permission: 'everyone' } as const
    const { unmount } = setup(props, true, {
      currentWorkspace: { role: 'admin' },
      pluginPolicy: adminsOnly,
    })
    expect(updateButton()).toBeInTheDocument()
    unmount()

    setup(props, true, { currentWorkspace: { role: 'editor' }, pluginPolicy: adminsOnly })
    expect(updateButton()).not.toBeInTheDocument()
  },
)

it.each([
  { source: PluginSource.marketplace, keys: ['plugin.model_config'], offered: true },
  { source: PluginSource.marketplace, keys: ['plugin.install'], offered: false },
  { source: PluginSource.github, keys: ['plugin.model_config'], offered: false },
  {
    source: PluginSource.github,
    keys: ['plugin.model_config', 'plugin.install'],
    offered: true,
  },
])('with RBAC offers a $source update to $keys: $offered', ({ source, keys, offered }) => {
  setup({ detail: { ...outdatedMarketplacePlugin, source } }, true, {
    systemFeatures: { enable_marketplace: true, rbac_enabled: true },
    workspacePermissionKeys: keys,
  })
  expect(updateButton() !== null).toBe(offered)
})
