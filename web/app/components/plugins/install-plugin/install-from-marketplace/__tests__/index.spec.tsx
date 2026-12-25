import type { PluginInstallTaskStartResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps } from 'react'
import type { Dependency, Plugin, PluginManifestInMarket } from '../../../types'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MARKETPLACE_API_PREFIX } from '@/features/marketplace/api'
import * as themeHooks from '@/features/theme/hooks'
import { consoleQuery } from '@/service/console'
import { startedTaskIconOptions } from '@/service/console/plugin-task-cache'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createPluginDeclarationFixture, createPluginEntity } from '@/test/fixtures/plugin'
import { PermissionType, PluginCategoryEnum, TaskStatus } from '../../../types'
import InstallFromMarketplace from '../index'

const { install, upgrade, installedPlugins, declaration, pollTask, marketplace, refresh } =
  vi.hoisted(() => ({
    install: vi.fn(),
    upgrade: vi.fn(),
    installedPlugins: vi.fn(),
    declaration: vi.fn(),
    pollTask: vi.fn(),
    marketplace: vi.fn(),
    refresh: vi.fn(),
  }))
vi.mock('@/service/marketplace', async (importOriginal) => {
  const { withMarketplaceResponses } = await import('@/test/marketplace-service')
  return withMarketplaceResponses(await importOriginal(), { pluginsByVersions: marketplace })
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.tasks.byTaskId.get': pollTask,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': installedPlugins,
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
      'workspaces.current.plugin.marketplace.pkg.get': declaration,
      'workspaces.current.plugin.install.marketplace.post': install,
      'workspaces.current.plugin.install.pkg.post': install,
      'workspaces.current.plugin.upgrade.marketplace.post': upgrade,
      'workspaces.current.plugin.permission.fetch.get': async () => ({
        install_permission: PermissionType.everyone,
        debug_permission: PermissionType.everyone,
      }),
    }),
  }
})
// Catalog refresh is independently covered by use-refresh-plugin-list.
vi.mock('../../hooks/use-refresh-plugin-list', () => ({
  default: () => ({ refreshPluginList: refresh }),
}))

const createMockManifest = (
  overrides: Partial<PluginManifestInMarket> = {},
): PluginManifestInMarket => ({
  plugin_unique_identifier: 'test-unique-identifier',
  name: 'test-plugin',
  org: 'test-org',
  icon: 'test-icon.png',
  label: { en_US: 'Test Plugin' },
  category: PluginCategoryEnum.tool,
  version: '1.0.0',
  latest_version: '1.0.0',
  brief: { en_US: 'A test plugin' },
  introduction: 'Introduction text',
  verified: true,
  install_count: 100,
  badges: [],
  verification: { authorized_category: 'community' },
  from: 'marketplace',
  ...overrides,
})

const createMockPlugin = (overrides: Partial<Plugin> = {}): Plugin => ({
  type: 'plugin',
  org: 'test-org',
  name: 'test-plugin',
  plugin_id: 'test-plugin-id',
  version: '1.0.0',
  latest_version: '1.0.0',
  latest_package_identifier: 'test-package-id',
  icon: 'test-icon.png',
  verified: true,
  label: { en_US: 'Test Plugin' },
  brief: { en_US: 'A test plugin' },
  description: { en_US: 'A test plugin description' },
  introduction: 'Introduction text',
  repository: 'https://github.com/test/plugin',
  category: PluginCategoryEnum.tool,
  install_count: 100,
  endpoint: { settings: [] },
  tags: [],
  badges: [],
  verification: { authorized_category: 'community' },
  from: 'marketplace',
  ...overrides,
})

const renderInstaller = (
  props: Partial<ComponentProps<typeof InstallFromMarketplace>> = {},
  options: ConsoleQueryTestOptions = {},
) => {
  const onClose = vi.fn()
  const onSuccess = vi.fn()
  const manifest = createMockManifest()
  const rendered = renderWithConsoleQuery(
    <InstallFromMarketplace
      uniqueIdentifier="test-unique-identifier"
      manifest={manifest}
      onClose={onClose}
      onSuccess={onSuccess}
      {...props}
    />,
    {
      accountProfileMeta: { currentVersion: '1.0.0' },
      workspacePermissionKeys: ['plugin.install', 'plugin.model_config'],
      systemFeatures: {
        enable_marketplace: true,
        rbac_enabled: true,
        plugin_installation_permission: {
          plugin_installation_scope: 'all',
          restrict_to_marketplace_only: false,
        },
      },
      ...options,
    },
  )
  return { ...rendered, onClose, onSuccess, manifest }
}

const installButton = () => screen.getByRole('button', { name: 'plugin.installModal.install' })
const successDialog = () =>
  screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
// The footer and the dialog dismiss button share a name; the footer is the visible text action.
const closeResult = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByText('common.operation.close'))

beforeEach(() => {
  vi.resetAllMocks()
  install.mockResolvedValue({ all_installed: true, task_id: '' })
  upgrade.mockResolvedValue({ all_installed: true, task_id: '' })
  installedPlugins.mockResolvedValue({ plugins: [] })
  declaration.mockResolvedValue({ manifest: createPluginDeclarationFixture() })
  pollTask.mockResolvedValue({
    task: {
      plugins: [{ plugin_unique_identifier: 'test-unique-identifier', status: TaskStatus.success }],
    },
  })
})

it('installs the displayed version once while pending, refreshes the catalog and completes on close', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<PluginInstallTaskStartResponse>()
  install.mockReturnValueOnce(pending.promise)
  const { onSuccess, onClose, manifest } = renderInstaller({
    uniqueIdentifier: 'selected-version-id',
  })
  expect(
    screen.getByRole('dialog', { name: 'plugin.installModal.installPlugin' }),
  ).toBeInTheDocument()
  expect(screen.getByText('Test Plugin')).toBeInTheDocument()
  expect(screen.getByText('1.0.0')).toBeInTheDocument()

  await user.click(installButton())
  const installing = await screen.findByRole('button', { name: 'plugin.installModal.installing' })
  expect(installing).toBeDisabled()
  expect(screen.queryByRole('button', { name: 'common.operation.cancel' })).not.toBeInTheDocument()
  await user.click(installing)
  expect(install).toHaveBeenCalledOnce()
  expect(onSuccess).not.toHaveBeenCalled()
  expect(refresh).not.toHaveBeenCalled()
  await act(async () => pending.resolve({ all_installed: true, task_id: '' }))
  await successDialog()

  expect(install).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: ['selected-version-id'] },
  })
  expect(upgrade).not.toHaveBeenCalled()
  expect(pollTask).not.toHaveBeenCalled()
  expect(refresh).toHaveBeenCalledExactlyOnceWith(manifest)
  expect(onSuccess).not.toHaveBeenCalled()
  expect(
    screen.queryByRole('button', { name: 'plugin.installModal.install' }),
  ).not.toBeInTheDocument()
  await closeResult(user)
  expect(onSuccess).toHaveBeenCalledOnce()
  expect(onClose).not.toHaveBeenCalled()
})

it.each(['common.operation.cancel', 'common.operation.close'])(
  'dismisses before installation through %s',
  async (name) => {
    const user = userEvent.setup()
    const { onClose, onSuccess } = renderInstaller()
    await user.click(screen.getByRole('button', { name }))
    expect(onClose).toHaveBeenCalledOnce()
    expect(onSuccess).not.toHaveBeenCalled()
    expect(install).not.toHaveBeenCalled()
  },
)

it('waits for a legacy task result without refreshing the catalog a second time', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<{
    task: { plugins: { plugin_unique_identifier: string; status: TaskStatus }[] }
  }>()
  install.mockResolvedValueOnce({ all_installed: false, task_id: 'task-123' })
  pollTask.mockReturnValueOnce(pending.promise)
  renderInstaller()
  await user.click(installButton())
  await waitFor(() =>
    expect(pollTask).toHaveBeenCalledExactlyOnceWith({ params: { task_id: 'task-123' } }),
  )
  expect(
    screen.queryByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' }),
  ).not.toBeInTheDocument()
  await act(async () =>
    pending.resolve({
      task: {
        plugins: [
          { plugin_unique_identifier: 'test-unique-identifier', status: TaskStatus.success },
        ],
      },
    }),
  )
  await successDialog()
  expect(refresh).not.toHaveBeenCalled()
})

it('hands a started task to the task list and closes without claiming installation succeeded', async () => {
  const user = userEvent.setup()
  const task: NonNullable<PluginInstallTaskStartResponse['task']> = {
    id: 'task-123',
    created_at: '2026-06-05T03:34:59Z',
    updated_at: '2026-06-05T03:34:59Z',
    status: TaskStatus.running,
    total_plugins: 1,
    completed_plugins: 0,
    plugins: [
      {
        plugin_unique_identifier: 'test-unique-identifier',
        plugin_id: 'test-plugin-id',
        source: 'marketplace',
        status: TaskStatus.pending,
        message: '',
        icon: 'test-icon.png',
        labels: { en_US: 'Test Plugin' },
      },
    ],
  }
  install.mockResolvedValueOnce({ all_installed: false, task_id: task.id, task })
  const { onClose, onSuccess, queryClient } = renderInstaller()
  await user.click(installButton())
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce())
  expect(
    queryClient.getQueryData(
      consoleQuery.workspaces.current.plugin.tasks.get.queryKey({
        input: { query: { page: 1, page_size: 100 } },
      }),
    ),
  ).toEqual({
    tasks: [expect.objectContaining({ id: task.id, status: TaskStatus.running })],
  })
  expect(pollTask).not.toHaveBeenCalled()
  expect(onSuccess).not.toHaveBeenCalled()
  expect(refresh).not.toHaveBeenCalled()
})

it('shows a failed task message and allows closing the result', async () => {
  const user = userEvent.setup()
  install.mockResolvedValueOnce({ all_installed: false, task_id: 'failed-task' })
  pollTask.mockResolvedValueOnce({
    task: {
      plugins: [
        {
          plugin_unique_identifier: 'test-unique-identifier',
          status: TaskStatus.failed,
          message: 'Package verification failed',
        },
      ],
    },
  })
  const { onSuccess } = renderInstaller()
  await user.click(installButton())
  await screen.findByRole('dialog', { name: 'plugin.installModal.installFailed' })
  expect(screen.getByText('Package verification failed')).toBeInTheDocument()
  expect(refresh).not.toHaveBeenCalled()
  await closeResult(user)
  expect(onSuccess).toHaveBeenCalledOnce()
})

it.each([
  ['Request rejected', 'Request rejected'],
  [new Error('Request rejected'), 'plugin.installModal.installFailedDesc'],
])('shows an installation request failure: %s', async (error, message) => {
  const user = userEvent.setup()
  install.mockRejectedValueOnce(error)
  renderInstaller()
  await user.click(installButton())
  await screen.findByRole('dialog', { name: 'plugin.installModal.installFailed' })
  expect(screen.getByText(message)).toBeInTheDocument()
  expect(refresh).not.toHaveBeenCalled()
  expect(pollTask).not.toHaveBeenCalled()
})

it('waits for installed-version lookup, then upgrades the existing plugin', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<{ plugins: ReturnType<typeof createPluginEntity>[] }>()
  installedPlugins.mockReturnValueOnce(pending.promise)
  renderInstaller({ manifest: createMockPlugin() })
  expect(installButton()).toBeDisabled()
  await user.click(installButton())
  expect(install).not.toHaveBeenCalled()
  const existingPlugin = createPluginEntity({
    plugin_id: 'test-plugin-id',
    plugin_unique_identifier: 'previous-version-id',
  })
  existingPlugin.declaration.version = '0.9.0'
  await act(async () => pending.resolve({ plugins: [existingPlugin] }))
  await waitFor(() => expect(installButton()).toBeEnabled())
  expect(screen.getByText('0.9.0 -> 1.0.0')).toBeInTheDocument()
  await user.click(installButton())
  await successDialog()
  expect(upgrade).toHaveBeenCalledExactlyOnceWith({
    body: {
      original_plugin_unique_identifier: 'previous-version-id',
      new_plugin_unique_identifier: 'test-unique-identifier',
    },
  })
  expect(install).not.toHaveBeenCalled()
})

it('recognizes an already installed package without submitting it again', async () => {
  installedPlugins.mockResolvedValueOnce({
    plugins: [
      createPluginEntity({
        plugin_id: 'test-plugin-id',
        plugin_unique_identifier: 'test-unique-identifier',
      }),
    ],
  })
  renderInstaller({ manifest: createMockPlugin() })
  await successDialog()
  expect(install).not.toHaveBeenCalled()
  expect(upgrade).not.toHaveBeenCalled()
})

it('blocks installation when the workspace scope disallows the plugin', async () => {
  const user = userEvent.setup()
  renderInstaller(
    {},
    { systemFeatures: { plugin_installation_permission: { plugin_installation_scope: 'none' } } },
  )
  expect(installButton()).toBeDisabled()
  await user.click(installButton())
  expect(install).not.toHaveBeenCalled()
})

const renderWithMinimumVersion = async (minimumVersion: string) => {
  const response = {
    manifest: createPluginDeclarationFixture({
      meta: { version: '1.0.0', minimum_dify_version: minimumVersion },
    }),
  }
  declaration.mockResolvedValueOnce(response)
  const { queryClient } = renderInstaller()
  await waitFor(() =>
    expect(
      queryClient.getQueryData(
        consoleQuery.workspaces.current.plugin.marketplace.pkg.get.queryKey({
          input: { query: { plugin_unique_identifier: 'test-unique-identifier' } },
        }),
      ),
    ).toEqual(response),
  )
}

it('warns when Dify 1.0.0 is older than the minimum version 2.0.0', async () => {
  await renderWithMinimumVersion('2.0.0')
  expect(await screen.findByText(/plugin.difyVersionNotCompatible/)).toBeInTheDocument()
})

it('does not warn when Dify 1.0.0 satisfies the minimum version 0.9.0', async () => {
  await renderWithMinimumVersion('0.9.0')
  expect(screen.queryByText(/plugin.difyVersionNotCompatible/)).not.toBeInTheDocument()
})

it('keeps a bundled package’s marketplace artwork through preview, task and result in dark mode', async ({
  onTestFinished,
}) => {
  const theme = vi.spyOn(themeHooks, 'useResolvedTheme').mockReturnValue('dark')
  onTestFinished(() => theme.mockRestore())
  const manifest = createPluginDeclarationFixture({
    author: 'test-org',
    name: 'packaged',
    icon: 'icon.svg',
    icon_dark: '_assets/dark.svg',
  })
  const identifier = 'test-org/packaged:1.0.0'
  const darkIcon = `${MARKETPLACE_API_PREFIX}/plugins/test-org/packaged/_assets/dark.svg`
  install.mockResolvedValueOnce({ all_installed: false, task_id: 'bundle-task' })
  pollTask.mockResolvedValueOnce({
    task: { plugins: [{ plugin_unique_identifier: identifier, status: TaskStatus.success }] },
  })
  const { queryClient } = renderInstaller({
    isBundle: true,
    dependencies: [{ type: 'package', value: { manifest, unique_identifier: identifier } }],
  })
  await waitFor(() => expect(screen.getByAltText('')).toHaveAttribute('src', darkIcon))
  await waitFor(() => expect(installButton()).toBeEnabled())
  await userEvent.setup().click(installButton())
  await successDialog()
  expect(screen.getByAltText('')).toHaveAttribute('src', darkIcon)
  expect(
    queryClient.getQueryData(startedTaskIconOptions('bundle-task', identifier).queryKey),
  ).toMatchObject({ icon_dark: darkIcon })
})

it('installs marketplace bundle dependencies through the real bundle flow', async () => {
  const user = userEvent.setup()
  const plugin = createMockPlugin({
    name: 'bundle-plugin',
    plugin_id: 'test-org/bundle-plugin',
    latest_package_identifier: 'test-org/bundle-plugin:1.0.0',
  })
  const dependencies: Dependency[] = [
    {
      type: 'marketplace',
      value: { marketplace_plugin_unique_identifier: plugin.latest_package_identifier },
    },
  ]
  marketplace.mockResolvedValueOnce({ data: { list: [{ plugin }] } })
  const { onClose, onSuccess } = renderInstaller({ isBundle: true, dependencies })
  await waitFor(() => expect(installButton()).toBeEnabled())
  await user.click(installButton())
  await successDialog()
  expect(install).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: [plugin.latest_package_identifier] },
  })
  expect(refresh).toHaveBeenCalledWith(undefined, true)
  await closeResult(user)
  expect(onClose).toHaveBeenCalledOnce()
  expect(onSuccess).not.toHaveBeenCalled()
})

it('does not install over an existing version for a member who may not update', async () => {
  const existingPlugin = createPluginEntity({
    plugin_id: 'test-plugin-id',
    plugin_unique_identifier: 'installed-identifier',
  })
  existingPlugin.declaration.version = '0.9.0'
  installedPlugins.mockResolvedValue({ plugins: [existingPlugin] })
  renderInstaller({ manifest: createMockPlugin() }, { workspacePermissionKeys: ['plugin.install'] })
  expect(await screen.findByText('0.9.0 -> 1.0.0')).toBeInTheDocument()
  expect(installButton()).toBeDisabled()
})
