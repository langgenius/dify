import type { Dependency, PackageDependency, Plugin } from '../../../types'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MARKETPLACE_API_PREFIX } from '@/features/marketplace/api'
import { startedTaskIconOptions } from '@/service/console/plugin-task-cache'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createPluginDeclarationFixture, createPluginEntity } from '@/test/fixtures/plugin'
import { PluginCategoryEnum, TaskStatus } from '../../../types'
import InstallBundle from '../index'

const {
  marketplace,
  checkTask,
  refresh,
  installRequest,
  uploadGithub,
  installGithub,
  installPackage,
  installedPlugins,
  upgrade,
  upgradeGithub,
  uninstall,
  policy,
} = vi.hoisted(() => ({
  marketplace: vi.fn(),
  checkTask: vi.fn(),
  refresh: vi.fn(),
  installRequest: vi.fn(),
  uploadGithub: vi.fn(),
  installGithub: vi.fn(),
  installPackage: vi.fn(),
  installedPlugins: vi.fn(),
  upgrade: vi.fn(),
  upgradeGithub: vi.fn(),
  uninstall: vi.fn(),
  policy: vi.fn(),
}))
vi.mock('@/service/marketplace', async (importOriginal) => {
  const { withMarketplaceResponses } = await import('@/test/marketplace-service')
  return withMarketplaceResponses(await importOriginal(), { pluginsByVersions: marketplace })
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.tasks.byTaskId.get': checkTask,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': installedPlugins,
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
      'workspaces.current.plugin.install.marketplace.post': installRequest,
      'workspaces.current.plugin.upload.github.post': uploadGithub,
      'workspaces.current.plugin.install.github.post': installGithub,
      'workspaces.current.plugin.install.pkg.post': installPackage,
      'workspaces.current.plugin.upgrade.marketplace.post': upgrade,
      'workspaces.current.plugin.upgrade.github.post': upgradeGithub,
      'workspaces.current.plugin.uninstall.post': uninstall,
      'workspaces.current.plugin.permission.fetch.get': policy,
    }),
  }
})
// Refreshing unrelated model/tool catalogs is independently covered by use-refresh-plugin-list.
vi.mock('../../hooks/use-refresh-plugin-list', () => ({
  default: () => ({ refreshPluginList: refresh }),
}))

const plugins: Plugin[] = ['finished', 'failed', 'running'].map((name) => ({
  type: 'plugin',
  org: 'test',
  name,
  plugin_id: `test/${name}`,
  version: '1.0.0',
  latest_version: '1.0.0',
  latest_package_identifier: `test/${name}:1.0.0`,
  icon: '',
  verified: true,
  label: { en_US: name },
  brief: { en_US: 'Test plugin' },
  description: { en_US: 'Test plugin' },
  introduction: '',
  repository: '',
  category: PluginCategoryEnum.tool,
  install_count: 1,
  endpoint: { settings: [] },
  tags: [],
  badges: [],
  verification: { authorized_category: 'community' },
  from: 'marketplace',
}))
const dependencies: Dependency[] = plugins.map((plugin) => ({
  type: 'marketplace',
  value: { marketplace_plugin_unique_identifier: plugin.latest_package_identifier },
}))

beforeEach(() => {
  vi.resetAllMocks()
  installedPlugins.mockResolvedValue({ plugins: [] })
  marketplace.mockResolvedValue({ data: { list: plugins.map((plugin) => ({ plugin })) } })
})

const renderInstall = (
  fromDSLPayload: Dependency[] = dependencies,
  options: ConsoleQueryTestOptions = {},
) => {
  const onInstalled = vi.fn()
  const onClose = vi.fn()
  const { queryClient } = renderWithConsoleQuery(
    <InstallBundle
      fromDSLPayload={fromDSLPayload}
      onInstallComplete={onInstalled}
      onClose={onClose}
    />,
    {
      workspacePermissionKeys: ['plugin.install'],
      features: { plugin_github_install_enabled: true },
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
  return { onInstalled, onClose, queryClient }
}

it('waits for marketplace metadata before rendering imported plugin icons', async () => {
  const metadata = createDeferred<{ data: { list: { plugin: Plugin }[] } }>()
  marketplace.mockReturnValue(metadata.promise)
  renderInstall([dependencies[0]!])

  expect(screen.queryByAltText('')).not.toBeInTheDocument()

  metadata.resolve({ data: { list: [{ plugin: plugins[0]! }] } })

  const icon = await screen.findByAltText('')
  expect(icon).toHaveAttribute('src', `${MARKETPLACE_API_PREFIX}/plugins/test/finished/icon`)
  expect(icon).toBeVisible()
})

it('keeps a pinned bundle task classified without borrowing artwork from the latest release', async () => {
  const user = userEvent.setup()
  const selected = plugins[0]!
  const identifier = `${selected.latest_package_identifier}@old`
  const newerIdentifier = 'test/finished:2.0.0@new'
  marketplace.mockResolvedValue({
    data: {
      list: [
        {
          plugin: {
            ...selected,
            latest_package_identifier: newerIdentifier,
            icon_dark: '_assets/night.svg',
          },
          version: { unique_identifier: identifier },
        },
      ],
    },
  })
  installRequest.mockResolvedValue({ all_installed: false, task_id: 'pinned-task' })
  checkTask.mockResolvedValue({
    task: {
      plugins: [
        {
          plugin_unique_identifier: identifier,
          status: TaskStatus.success,
        },
      ],
    },
  })
  const { onInstalled, queryClient } = renderInstall([dependencies[0]!])
  const button = await screen.findByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  expect(screen.queryByAltText('')).not.toBeInTheDocument()
  await user.click(button)
  expect(installRequest).toHaveBeenCalledWith({ body: { plugin_unique_identifiers: [identifier] } })
  await waitFor(() =>
    expect(
      queryClient.getQueryData(startedTaskIconOptions('pinned-task', identifier).queryKey),
    ).toMatchObject({
      category: 'tool',
      icon: '',
      icon_dark: undefined,
    }),
  )
  expect(
    queryClient.getQueryData(startedTaskIconOptions('pinned-task', newerIdentifier).queryKey),
  ).toBeUndefined()
  await waitFor(() =>
    expect(onInstalled).toHaveBeenCalledWith(
      expect.anything(),
      [{ success: true, isFromMarketPlace: true }],
      expect.anything(),
    ),
  )
  expect(screen.queryByAltText('')).not.toBeInTheDocument()
})

it('aggregates finished, failed and running installs and polls only the unfinished task', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<{ all_installed: boolean; task_id: string }>()
  const install = installRequest.mockImplementation(
    async ({ body }: { body: { plugin_unique_identifiers: string[] } }) => {
      const id = body.plugin_unique_identifiers[0]
      if (id === plugins[1]!.latest_package_identifier) throw new Error('Installation rejected')
      if (id === plugins[2]!.latest_package_identifier) return pending.promise
      return { all_installed: true, task_id: '' }
    },
  )
  checkTask.mockResolvedValue({
    task: {
      plugins: [
        {
          plugin_unique_identifier: plugins[2]!.latest_package_identifier,
          status: TaskStatus.success,
        },
      ],
    },
  })
  const { onInstalled, onClose, queryClient } = renderInstall()
  const button = await screen.findByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  await user.click(button)
  await screen.findByRole('button', { name: 'plugin.installModal.installing' })
  expect(
    screen.getByRole('dialog', { name: 'plugin.installModal.installPlugin' }),
  ).toBeInTheDocument()
  expect(onInstalled).not.toHaveBeenCalled()
  expect(install).toHaveBeenCalledTimes(3)
  pending.resolve({ all_installed: false, task_id: 'running-task' })
  await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
  expect(
    screen.getByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' }),
  ).toBeInTheDocument()
  expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  expect(checkTask).toHaveBeenCalledExactlyOnceWith({ params: { task_id: 'running-task' } })
  expect(
    queryClient.getQueryData(
      startedTaskIconOptions('running-task', plugins[2]!.latest_package_identifier).queryKey,
    ),
  ).toMatchObject({ category: plugins[2]!.category })
  expect(onInstalled).toHaveBeenCalledWith(
    expect.arrayContaining(plugins.map(({ plugin_id }) => expect.objectContaining({ plugin_id }))),
    [
      { success: true, isFromMarketPlace: true },
      { success: false, isFromMarketPlace: true },
      { success: true, isFromMarketPlace: true },
    ],
    plugins.map(() => ({
      hasInstalled: false,
      installedVersion: undefined,
      toInstallVersion: '1.0.0',
    })),
  )
  await user.click(screen.getAllByRole('button', { name: 'common.operation.close' }).at(-1)!)
  expect(onClose).toHaveBeenCalledOnce()
})

it('reports failed requests without polling or refreshing installed plugins', async () => {
  const user = userEvent.setup()
  installRequest.mockRejectedValue(new Error('Installation rejected'))
  const { onInstalled } = renderInstall()
  const button = await screen.findByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  await user.click(button)
  await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
  expect(onInstalled).toHaveBeenCalledWith(
    expect.any(Array),
    plugins.map(() => ({ success: false, isFromMarketPlace: true })),
    expect.any(Array),
  )
  expect(checkTask).not.toHaveBeenCalled()
  expect(refresh).not.toHaveBeenCalled()
  expect(
    screen.queryByRole('button', { name: 'plugin.installModal.install' }),
  ).not.toBeInTheDocument()
})

it('installs only selected plugins and refreshes the catalog after immediate success', async () => {
  const user = userEvent.setup()
  const install = installRequest.mockResolvedValue({ all_installed: true, task_id: '' })
  const { onInstalled } = renderInstall()
  const button = await screen.findByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  await user.click(screen.getByRole('checkbox', { name: 'common.operation.deSelectAll' }))
  expect(button).toBeDisabled()
  await user.click(screen.getByRole('checkbox', { name: 'finished' }))
  await user.click(button)
  await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
  expect(install).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: [plugins[0]!.latest_package_identifier] },
  })
  expect(refresh).toHaveBeenCalledWith(undefined, true)
  expect(checkTask).not.toHaveBeenCalled()
})

it('keeps rows locked until the installed check settles, then selects every plugin', async () => {
  const installed = createDeferred<{ plugins: [] }>()
  installedPlugins.mockReturnValue(installed.promise)
  renderInstall()
  const finished = await screen.findByRole('checkbox', { name: 'finished' })
  expect(finished).toHaveAttribute('aria-disabled', 'true')
  installed.resolve({ plugins: [] })
  await waitFor(() => expect(finished).toBeChecked())
  for (const name of ['failed', 'running'])
    expect(screen.getByRole('checkbox', { name })).toBeChecked()
})

it('reports selected plugins in bundle order whatever order they were ticked in', async () => {
  const user = userEvent.setup()
  const install = installRequest.mockResolvedValue({ all_installed: true, task_id: '' })
  const { onInstalled } = renderInstall()
  const button = await screen.findByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  await user.click(screen.getByRole('checkbox', { name: 'common.operation.deSelectAll' }))
  await user.click(screen.getByRole('checkbox', { name: 'running' }))
  await user.click(screen.getByRole('checkbox', { name: 'finished' }))
  expect(screen.getByRole('checkbox', { name: 'common.operation.selectAll' })).toHaveAttribute(
    'data-indeterminate',
  )
  await user.click(button)
  await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
  expect(install.mock.calls.map(([input]) => input.body.plugin_unique_identifiers)).toEqual([
    [plugins[0]!.latest_package_identifier],
    [plugins[2]!.latest_package_identifier],
  ])
  expect(onInstalled).toHaveBeenCalledWith(
    [expect.objectContaining({ name: 'finished' }), expect.objectContaining({ name: 'running' })],
    [
      { success: true, isFromMarketPlace: true },
      { success: true, isFromMarketPlace: true },
    ],
    expect.any(Array),
  )
})

it.each(['common.operation.cancel', 'common.operation.close'])(
  'allows %s before plugin metadata is ready without starting installation',
  async (name) => {
    const user = userEvent.setup()
    marketplace.mockReturnValue(new Promise(() => {}))
    const { onClose, onInstalled } = renderInstall()
    expect(screen.getByRole('button', { name: 'plugin.installModal.install' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name }))
    expect(onClose).toHaveBeenCalledOnce()
    expect(installRequest).not.toHaveBeenCalled()
    expect(onInstalled).not.toHaveBeenCalled()
  },
)

const packageDependency: PackageDependency = {
  type: 'package',
  value: {
    unique_identifier: 'test/local:2.0.0',
    manifest: createPluginDeclarationFixture({
      author: 'test',
      name: 'local',
      version: '2.0.0',
      label: { ...createPluginDeclarationFixture().label, en_US: 'Local plugin' },
    }),
  },
}
const githubDependency: Dependency = {
  type: 'github',
  value: { repo: 'test/github', release: 'v3.0.0', packages: 'plugin.difypkg' },
}

it('keeps mixed-source results and version changes aligned with their dependencies', async () => {
  const user = userEvent.setup()
  marketplace.mockResolvedValue({ data: { list: [{ plugin: plugins[0] }] } })
  const installed = createPluginEntity({
    plugin_id: 'test/finished',
    plugin_unique_identifier: 'test/finished:0.9.0',
  })
  installed.declaration.version = '0.9.0'
  installedPlugins.mockResolvedValue({ plugins: [installed] })
  uploadGithub.mockResolvedValue({
    unique_identifier: 'test/github:3.0.0',
    manifest: createPluginDeclarationFixture({
      author: 'test',
      name: 'github',
      version: '3.0.0',
      label: { ...createPluginDeclarationFixture().label, en_US: 'GitHub plugin' },
    }),
  })
  installPackage.mockResolvedValue({ all_installed: true, task_id: '' })
  upgrade.mockResolvedValue({ all_installed: true, task_id: '' })
  installGithub.mockRejectedValue(new Error('Package rejected'))
  const { onInstalled } = renderInstall([packageDependency, dependencies[0]!, githubDependency], {
    workspacePermissionKeys: ['plugin.install', 'plugin.model_config'],
  })
  const button = screen.getByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  for (const name of ['local', 'finished', 'github']) {
    expect(screen.getByRole('checkbox', { name })).toBeChecked()
  }
  await user.click(button)
  await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
  expect(installPackage).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: ['test/local:2.0.0'] },
  })
  expect(installGithub).toHaveBeenCalledExactlyOnceWith({
    body: {
      repo: 'test/github',
      version: 'v3.0.0',
      package: 'plugin.difypkg',
      plugin_unique_identifier: 'test/github:3.0.0',
    },
  })
  expect(upgrade).toHaveBeenCalledExactlyOnceWith({
    body: {
      original_plugin_unique_identifier: 'test/finished:0.9.0',
      new_plugin_unique_identifier: 'test/finished:1.0.0',
    },
  })
  expect(installRequest).not.toHaveBeenCalled()
  expect(onInstalled).toHaveBeenCalledWith(
    [
      expect.objectContaining({ name: 'local' }),
      expect.objectContaining({ name: 'finished' }),
      expect.objectContaining({ name: 'github' }),
    ],
    [
      { success: true, isFromMarketPlace: false },
      { success: true, isFromMarketPlace: true },
      { success: false, isFromMarketPlace: false },
    ],
    [
      { hasInstalled: false, installedVersion: undefined, toInstallVersion: '2.0.0' },
      { hasInstalled: true, installedVersion: '0.9.0', toInstallVersion: '1.0.0' },
      { hasInstalled: false, installedVersion: undefined, toInstallVersion: '3.0.0' },
    ],
  )
  expect(screen.getByText('0.9.0 -> 1.0.0')).toBeInTheDocument()
  expect(screen.getByText('2.0.0')).toBeInTheDocument()
  expect(screen.getByText('3.0.0')).toBeInTheDocument()
})

it('excludes failed metadata loads from selection and installs the remaining package', async () => {
  const user = userEvent.setup()
  marketplace.mockRejectedValue(new Error('Marketplace unavailable'))
  uploadGithub.mockRejectedValue(new Error('GitHub unavailable'))
  installPackage.mockResolvedValue({ all_installed: true, task_id: '' })
  const { onInstalled } = renderInstall([dependencies[0]!, githubDependency, packageDependency])
  await waitFor(() =>
    expect(screen.getAllByText('plugin.installModal.pluginLoadError')).toHaveLength(2),
  )
  const button = screen.getByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  expect(screen.getByRole('checkbox', { name: 'local' })).toBeChecked()
  await user.click(screen.getByRole('checkbox', { name: 'common.operation.deSelectAll' }))
  expect(button).toBeDisabled()
  await user.click(screen.getByRole('checkbox', { name: 'common.operation.selectAll' }))
  await user.click(button)
  await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
  expect(onInstalled).toHaveBeenCalledWith(
    [expect.objectContaining({ name: 'local' })],
    [{ success: true, isFromMarketPlace: false }],
    [{ hasInstalled: false, installedVersion: undefined, toInstallVersion: '2.0.0' }],
  )
  expect(installPackage).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: ['test/local:2.0.0'] },
  })
  expect(installRequest).not.toHaveBeenCalled()
  expect(installGithub).not.toHaveBeenCalled()
})

it('excludes restricted plugins when selecting all and prevents selecting them individually', async () => {
  const user = userEvent.setup()
  marketplace.mockResolvedValue({
    data: {
      list: [
        { plugin: { ...plugins[0], verification: { authorized_category: 'langgenius' } } },
        { plugin: plugins[1] },
      ],
    },
  })
  installRequest.mockResolvedValue({ all_installed: true, task_id: '' })
  const { onInstalled } = renderInstall(dependencies.slice(0, 2), {
    systemFeatures: {
      enable_marketplace: true,
      plugin_installation_permission: {
        plugin_installation_scope: 'official_only',
        restrict_to_marketplace_only: false,
      },
    },
  })
  const button = screen.getByRole('button', { name: 'plugin.installModal.install' })
  await waitFor(() => expect(button).toBeEnabled())
  const restricted = screen.getByRole('checkbox', { name: 'failed' })
  expect(restricted).toHaveAttribute('aria-disabled', 'true')
  await user.click(restricted)
  expect(restricted).not.toBeChecked()
  expect(screen.getByRole('checkbox', { name: 'finished' })).toBeChecked()
  await user.click(button)
  await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
  expect(installRequest).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: ['test/finished:1.0.0'] },
  })
})

it('keeps installation disabled when the marketplace is off', async () => {
  renderInstall([packageDependency], {
    systemFeatures: { enable_marketplace: false, rbac_enabled: true },
  })
  // Everything else the button waits for is ready.
  await waitFor(() => expect(screen.getByRole('checkbox', { name: 'local' })).toBeChecked())
  expect(screen.getByRole('button', { name: 'plugin.installModal.install' })).toBeDisabled()
})

const githubPackage = {
  unique_identifier: 'test/github:3.0.0',
  manifest: createPluginDeclarationFixture({ author: 'test', name: 'github', version: '3.0.0' }),
}
const installedVersion = (name: string) => {
  const installed = createPluginEntity({
    plugin_id: `test/${name}`,
    plugin_unique_identifier: `test/${name}:0.9.0`,
  })
  installed.declaration.version = '0.9.0'
  return installed
}

describe('what the member may do with each item', () => {
  // `finished`, `github` and `local` are installed, `failed` is new.
  it.each([
    { keys: ['plugin.install'], selected: ['failed'] },
    { keys: ['plugin.model_config'], selected: ['finished'] },
    { keys: ['plugin.install', 'plugin.delete'], selected: ['failed', 'local'] },
    {
      keys: ['plugin.install', 'plugin.model_config'],
      selected: ['finished', 'failed', 'github'],
    },
    { keys: [], selected: [] },
  ])('with $keys selects only $selected', async ({ keys, selected }) => {
    const user = userEvent.setup()
    marketplace.mockResolvedValue({
      data: { list: [{ plugin: plugins[0] }, { plugin: plugins[1] }] },
    })
    uploadGithub.mockResolvedValue(githubPackage)
    installedPlugins.mockResolvedValue({
      plugins: ['finished', 'github', 'local'].map(installedVersion),
    })
    renderInstall([dependencies[0]!, dependencies[1]!, githubDependency, packageDependency], {
      workspacePermissionKeys: keys,
    })
    await waitFor(() => expect(screen.getAllByText(/^0\.9\.0 -> /)).toHaveLength(3))

    const names = ['finished', 'failed', 'github', 'local']
    const checked = () =>
      names.filter(
        (name) => screen.getByRole('checkbox', { name }).getAttribute('aria-checked') === 'true',
      )
    expect(checked()).toEqual(selected)
    const refused = names.filter((name) => !selected.includes(name))
    for (const name of refused) {
      const checkbox = screen.getByRole('checkbox', { name })
      expect(checkbox).toHaveAttribute('aria-disabled', 'true')
      await user.click(checkbox)
    }
    expect(checked()).toEqual(selected)
    expect(screen.queryAllByText('plugin.installModal.installWarning')).toHaveLength(refused.length)
    expect(
      screen.getByRole('button', { name: 'plugin.installModal.install' }).hasAttribute('disabled'),
    ).toBe(selected.length === 0)
  })

  it('selects nothing before the workspace policy is known', async () => {
    const response = createDeferred<unknown>()
    policy.mockReturnValue(response.promise)
    renderInstall([packageDependency], {
      pluginPolicy: null,
      systemFeatures: { enable_marketplace: true, rbac_enabled: false },
    })
    const checkbox = await screen.findByRole('checkbox', { name: 'local' })
    await waitFor(() => expect(installedPlugins).toHaveBeenCalled())
    await act(async () => {})
    expect(checkbox).not.toBeChecked()
    expect(screen.queryByText('plugin.installModal.installWarning')).not.toBeInTheDocument()

    response.resolve({ install_permission: 'everyone', debug_permission: 'everyone' })
    await waitFor(() => expect(checkbox).toBeChecked())
  })
})

describe('an installed GitHub plugin', () => {
  const renderGitHubUpgrade = (dependency = githubDependency) => {
    uploadGithub.mockResolvedValue(githubPackage)
    upgradeGithub.mockResolvedValue({ all_installed: true, task_id: '' })
    return renderInstall([dependency], {
      workspacePermissionKeys: ['plugin.install', 'plugin.model_config'],
    })
  }
  const submit = async () => {
    const button = await screen.findByRole('button', { name: 'plugin.installModal.install' })
    await waitFor(() => expect(button).toBeEnabled())
    await userEvent.setup().click(button)
  }

  it('is upgraded from GitHub, so that it keeps its source', async () => {
    installedPlugins.mockResolvedValue({ plugins: [installedVersion('github')] })
    const { onInstalled } = renderGitHubUpgrade()
    await submit()
    await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
    expect(upgradeGithub).toHaveBeenCalledExactlyOnceWith({
      body: {
        repo: 'test/github',
        version: 'v3.0.0',
        package: 'plugin.difypkg',
        original_plugin_unique_identifier: 'test/github:0.9.0',
        new_plugin_unique_identifier: 'test/github:3.0.0',
      },
    })
    expect(upgrade).not.toHaveBeenCalled()
    expect(installGithub).not.toHaveBeenCalled()
  })

  it('is left alone when the bundle names the installed version', async () => {
    installedPlugins.mockResolvedValue({
      plugins: [
        createPluginEntity({
          plugin_id: 'test/github',
          plugin_unique_identifier: githubPackage.unique_identifier,
        }),
      ],
    })
    const { onInstalled } = renderGitHubUpgrade({
      type: 'github',
      value: {
        ...githubDependency.value,
        github_plugin_unique_identifier: githubPackage.unique_identifier,
      },
    })
    await submit()
    await waitFor(() => expect(onInstalled).toHaveBeenCalledOnce())
    expect(onInstalled.mock.lastCall?.[1]).toEqual([{ success: true, isFromMarketPlace: false }])
    expect(upgradeGithub).not.toHaveBeenCalled()
  })
})
