import type { PluginInstallTaskStartResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { API_PREFIX } from '@/config'
import { startedTaskIconOptions } from '@/service/console/plugin-task-cache'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createPluginDeclarationFixture, createPluginEntity } from '@/test/fixtures/plugin'
import { PermissionType, TaskStatus } from '../../../types'
import { LocalPackageInstallDialog } from '../index'

const { uploadPkg, uploadBundle, install, installedPlugins, uninstall, pollTask, refresh } =
  vi.hoisted(() => ({
    uploadPkg: vi.fn(),
    uploadBundle: vi.fn(),
    install: vi.fn(),
    installedPlugins: vi.fn(),
    uninstall: vi.fn(),
    pollTask: vi.fn(),
    refresh: vi.fn(),
  }))
// Package uploads opt out of the client timeout through the upload-progress transport.
const uploadOptions = { context: { onUploadProgress: expect.any(Function) } }
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.tasks.byTaskId.get': pollTask,
      'workspaces.current.plugin.upload.pkg.post': uploadPkg,
      'workspaces.current.plugin.upload.bundle.post': uploadBundle,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': installedPlugins,
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
      'workspaces.current.plugin.install.pkg.post': install,
      'workspaces.current.plugin.uninstall.post': uninstall,
      'workspaces.current.plugin.permission.fetch.get': async () => ({
        install_permission: PermissionType.everyone,
        debug_permission: PermissionType.everyone,
      }),
    }),
  }
})
// Refreshing the separate model/tool catalogs is covered by use-refresh-plugin-list.
vi.mock('../../hooks/use-refresh-plugin-list', () => ({
  default: () => ({ refreshPluginList: refresh }),
}))

const manifest = createPluginDeclarationFixture({
  author: 'test',
  name: 'local',
  label: { ...createPluginDeclarationFixture().label, en_US: 'Local plugin' },
})
const uploadedPackage = { unique_identifier: 'test/local:1.0.0', manifest }
const file = new File(['package'], 'local.difypkg', { type: 'application/octet-stream' })
const renderInstaller = (selectedFile = file, options: ConsoleQueryTestOptions = {}) => {
  const handle = createDialogHandle<File>()
  const { queryClient } = renderWithConsoleQuery(<LocalPackageInstallDialog handle={handle} />, {
    accountProfileMeta: { currentVersion: '1.0.0' },
    currentWorkspace: { id: 'local-install-workspace' },
    workspacePermissionKeys: ['plugin.install'],
    systemFeatures: {
      enable_marketplace: true,
      rbac_enabled: true,
      plugin_installation_permission: {
        plugin_installation_scope: 'all',
        restrict_to_marketplace_only: false,
      },
    },
    ...options,
  })
  act(() => handle.openWithPayload(selectedFile))
  return { queryClient }
}
const installButton = () => screen.getByRole('button', { name: 'plugin.installModal.install' })
const startInstall = async (user: ReturnType<typeof userEvent.setup>) => {
  await screen.findByText('plugin.installModal.readyToInstall')
  await waitFor(() => expect(installButton()).toBeEnabled())
  await user.click(installButton())
}

beforeEach(() => {
  vi.resetAllMocks()
  uploadPkg.mockResolvedValue(uploadedPackage)
  installedPlugins.mockResolvedValue({ plugins: [] })
  install.mockResolvedValue({ all_installed: true, task_id: '' })
  uninstall.mockResolvedValue({})
})

it('uploads the file, prevents duplicate installs while pending, and shows the completed package', async () => {
  const user = userEvent.setup()
  const uploaded = createDeferred<typeof uploadedPackage>()
  const started = createDeferred<PluginInstallTaskStartResponse>()
  uploadPkg.mockReturnValue(uploaded.promise)
  install.mockReturnValue(started.promise)
  renderInstaller()
  expect(screen.getByText(/plugin.installModal.uploadingPackage/)).toHaveTextContent(
    'local.difypkg',
  )
  expect(installButton()).toBeDisabled()
  expect(uploadPkg).toHaveBeenCalledExactlyOnceWith({ body: { pkg: file } }, uploadOptions)
  expect(uploadBundle).not.toHaveBeenCalled()
  uploaded.resolve(uploadedPackage)
  await startInstall(user)
  expect(screen.queryByText(/plugin.installModal.uploadingPackage/)).not.toBeInTheDocument()
  const pendingButton = screen.getByRole('button', { name: 'plugin.installModal.installing' })
  expect(pendingButton).toBeDisabled()
  expect(screen.queryByRole('button', { name: 'common.operation.cancel' })).not.toBeInTheDocument()
  await user.click(pendingButton)
  expect(install).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: ['test/local:1.0.0'] },
  })
  started.resolve({ all_installed: true, task_id: '' })
  await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
  expect(screen.getByText('Local plugin')).toBeInTheDocument()
  expect(screen.getByText('1.0.0')).toBeInTheDocument()
  expect(refresh).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      name: 'local',
      icon: `${API_PREFIX}/workspaces/current/plugin/icon?tenant_id=local-install-workspace&filename=test-icon.png`,
    }),
  )
  expect(pollTask).not.toHaveBeenCalled()
  await user.click(screen.getAllByRole('button', { name: 'common.operation.close' }).at(-1)!)
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})

it.each(['common.operation.cancel', 'common.operation.close'])(
  'allows %s while upload is pending without installing',
  async (name) => {
    const user = userEvent.setup()
    uploadPkg.mockReturnValue(new Promise(() => {}))
    renderInstaller()
    await user.click(screen.getByRole('button', { name }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(install).not.toHaveBeenCalled()
  },
)

it.each([
  {
    reason: 'server error',
    error: createHttpError(new Response(null, { status: 413 }), { message: 'File too large' }),
    message: 'File too large',
  },
  {
    reason: 'transport error',
    error: new TypeError('Failed to fetch'),
    message: 'plugin.installModal.uploadFailed',
  },
])('shows $reason from upload and allows closing the failure', async ({ error, message }) => {
  const user = userEvent.setup()
  uploadPkg.mockRejectedValue(error)
  renderInstaller()
  await screen.findByRole('dialog', { name: 'plugin.installModal.uploadFailed' })
  expect(screen.getAllByText(message).length).toBeGreaterThan(0)
  expect(
    screen.queryByRole('button', { name: 'plugin.installModal.install' }),
  ).not.toBeInTheDocument()
  expect(install).not.toHaveBeenCalled()
  await user.click(screen.getAllByRole('button', { name: 'common.operation.close' }).at(-1)!)
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})

it.each(['local.difypkg', 'local.difybndl'])(
  'rejects an invalid upload response for %s before installing',
  async (name) => {
    uploadPkg.mockResolvedValue({})
    uploadBundle.mockResolvedValue({})
    renderInstaller(new File(['invalid'], name))
    await screen.findByRole('dialog', { name: 'plugin.installModal.uploadFailed' })
    expect(
      screen.queryByRole('button', { name: 'plugin.installModal.install' }),
    ).not.toBeInTheDocument()
    expect(install).not.toHaveBeenCalled()
  },
)

it('waits for installed-version lookup, then preserves credentials before replacing the package', async () => {
  const user = userEvent.setup()
  const previous = createPluginEntity({
    id: 'old-installation',
    plugin_id: 'test/local',
    plugin_unique_identifier: 'test/local:0.9.0',
  })
  previous.declaration.version = '0.9.0'
  const lookup = createDeferred<{ plugins: (typeof previous)[] }>()
  const removal = createDeferred<void>()
  installedPlugins.mockReturnValue(lookup.promise)
  uninstall.mockReturnValue(removal.promise)
  renderInstaller(file, { workspacePermissionKeys: ['plugin.install', 'plugin.delete'] })
  await screen.findByText('plugin.installModal.readyToInstall')
  expect(installButton()).toBeDisabled()
  lookup.resolve({ plugins: [previous] })
  await screen.findByText('0.9.0 -> 1.0.0')
  await startInstall(user)
  expect(uninstall).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_installation_id: 'old-installation', preserve_credentials: true },
  })
  expect(install).not.toHaveBeenCalled()
  removal.resolve()
  await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
  expect(install).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: ['test/local:1.0.0'] },
  })
})

it.each([
  { rbac: true, keys: ['plugin.install'], allowed: false },
  { rbac: true, keys: ['plugin.install', 'plugin.delete'], allowed: true },
  { rbac: false, keys: ['plugin.install'], allowed: true },
])(
  'lets a member replace an installed plugin with RBAC $rbac and $keys: $allowed',
  async ({ rbac, keys, allowed }) => {
    const previous = createPluginEntity({
      plugin_id: 'test/local',
      plugin_unique_identifier: 'test/local:0.9.0',
    })
    previous.declaration.version = '0.9.0'
    installedPlugins.mockResolvedValue({ plugins: [previous] })
    renderInstaller(file, {
      currentWorkspace: { role: 'editor' },
      systemFeatures: { rbac_enabled: rbac },
      workspacePermissionKeys: keys,
    })
    await screen.findByText('0.9.0 -> 1.0.0')
    expect(installButton().hasAttribute('disabled')).toBe(!allowed)
  },
)

it('installs a new plugin without the permission to delete plugins', async () => {
  const user = userEvent.setup()
  renderInstaller(file, { workspacePermissionKeys: ['plugin.install'] })
  await startInstall(user)
  await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
  expect(install).toHaveBeenCalledOnce()
  expect(uninstall).not.toHaveBeenCalled()
})

it('skips reinstalling an identical package', async () => {
  installedPlugins.mockResolvedValue({
    plugins: [
      createPluginEntity({ plugin_id: 'test/local', plugin_unique_identifier: 'test/local:1.0.0' }),
    ],
  })
  renderInstaller()
  await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
  expect(install).not.toHaveBeenCalled()
  expect(uninstall).not.toHaveBeenCalled()
})

it('recognizes an installed package that names no author', async () => {
  uploadPkg.mockResolvedValue({
    unique_identifier: 'local:1.0.0',
    manifest: { ...manifest, author: null },
  })
  installedPlugins.mockResolvedValue({
    plugins: [createPluginEntity({ plugin_id: 'local', plugin_unique_identifier: 'local:1.0.0' })],
  })
  renderInstaller()
  await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
  expect(install).not.toHaveBeenCalled()
})

const runAsyncTask = async (status: TaskStatus, dialogName: string) => {
  const user = userEvent.setup()
  const task = createDeferred<{
    task: { plugins: { plugin_unique_identifier: string; status: TaskStatus; message: string }[] }
  }>()
  install.mockResolvedValue({ all_installed: false, task_id: 'install-task' })
  pollTask.mockReturnValue(task.promise)
  const { queryClient } = renderInstaller()
  await startInstall(user)
  await waitFor(() =>
    expect(pollTask).toHaveBeenCalledExactlyOnceWith({ params: { task_id: 'install-task' } }),
  )
  expect(
    queryClient.getQueryData(
      startedTaskIconOptions('install-task', uploadedPackage.unique_identifier).queryKey,
    ),
  ).toMatchObject({ category: manifest.category, icon: expect.stringContaining('test-icon.png') })
  expect(screen.getByRole('button', { name: 'plugin.installModal.installing' })).toBeDisabled()
  task.resolve({
    task: {
      plugins: [
        {
          plugin_unique_identifier: 'test/local:1.0.0',
          status,
          message: 'Dependency unavailable',
        },
      ],
    },
  })
  await screen.findByRole('dialog', { name: dialogName })
}

it('shows the asynchronous task success result', async () => {
  await runAsyncTask(TaskStatus.success, 'plugin.installModal.installedSuccessfully')
  expect(refresh).not.toHaveBeenCalled()
})

it('shows the asynchronous task failure result', async () => {
  await runAsyncTask(TaskStatus.failed, 'plugin.installModal.installFailed')
  expect(screen.getByText('Dependency unavailable')).toBeInTheDocument()
  expect(refresh).not.toHaveBeenCalled()
})

it('shows a generic installation failure when the install request rejects', async () => {
  const user = userEvent.setup()
  install.mockRejectedValue(new Error('Connection failed'))
  renderInstaller()
  await startInstall(user)
  await screen.findByRole('dialog', { name: 'plugin.installModal.installFailed' })
  expect(screen.getByText('plugin.installModal.installFailedDesc')).toBeInTheDocument()
  expect(refresh).not.toHaveBeenCalled()
})

it('uploads a bundle and installs its returned package dependency', async () => {
  const user = userEvent.setup()
  const bundle = new File(['bundle'], 'local.difybndl')
  uploadBundle.mockResolvedValue(
    ['bundled'].map((name) => ({
      type: 'package',
      value: {
        unique_identifier: `test/${name}:1.0.0`,
        manifest: createPluginDeclarationFixture({ author: 'test', name }),
      },
    })),
  )
  renderInstaller(bundle)
  await waitFor(() => expect(installButton()).toBeEnabled())
  await user.click(installButton())
  await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
  expect(uploadBundle).toHaveBeenCalledExactlyOnceWith({ body: { bundle } }, uploadOptions)
  expect(uploadPkg).not.toHaveBeenCalled()
  expect(install).toHaveBeenCalledExactlyOnceWith({
    body: { plugin_unique_identifiers: ['test/bundled:1.0.0'] },
  })
  expect(
    screen.getByText('plugin.installModal.installedSuccessfullyCountDesc:{"num":1}'),
  ).toBeInTheDocument()
})

const renderWithMinimumVersion = async (
  currentVersion: string | null,
  minimum: string | undefined,
) => {
  uploadPkg.mockResolvedValue({
    ...uploadedPackage,
    manifest: { ...manifest, meta: { version: '1.0.0', minimum_dify_version: minimum } },
  })
  renderInstaller(file, { accountProfileMeta: { currentVersion } })
  await screen.findByText('plugin.installModal.readyToInstall')
  await waitFor(() => expect(installButton()).toBeEnabled())
}

it('warns about an incompatible minimum Dify version without blocking installation', async () => {
  await renderWithMinimumVersion('1.0.0', '2.0.0')
  expect(screen.getByText(/plugin.difyVersionNotCompatible/)).toHaveTextContent('2.0.0')
})

it.each([
  { currentVersion: '1.0.0', minimum: '0.8.0' },
  { currentVersion: '1.0.0', minimum: undefined },
  { currentVersion: null, minimum: '2.0.0' },
])(
  'does not warn about compatibility for Dify $currentVersion and minimum $minimum',
  async ({ currentVersion, minimum }) => {
    await renderWithMinimumVersion(currentVersion, minimum)
    expect(screen.queryByText(/plugin.difyVersionNotCompatible/)).not.toBeInTheDocument()
  },
)
