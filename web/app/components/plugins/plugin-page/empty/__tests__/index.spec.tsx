import type { UpdatePluginPayload } from '../../../types'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import { LocalPackageInstallDialog } from '@/app/components/plugins/install-plugin/install-from-local-package'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import Empty from '../index'

function EmptyWithInstallers({ isFiltering }: { isFiltering: boolean }) {
  const [githubDialog] = useState(() => createDialogHandle<UpdatePluginPayload>())
  const [localPackageDialog] = useState(() => createDialogHandle<File>())
  return (
    <>
      <Empty
        githubDialog={githubDialog}
        isFiltering={isFiltering}
        localPackageDialog={localPackageDialog}
      />
      <GitHubInstallDialog handle={githubDialog} />
      <LocalPackageInstallDialog handle={localPackageDialog} />
    </>
  )
}

const requests = vi.hoisted(() => ({ upload: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': () => ({ plugins: [] }),
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.permission.fetch.get': () => ({
        install_permission: 'everyone',
        debug_permission: 'everyone',
      }),
      'workspaces.current.plugin.tasks.get': () => ({ tasks: [] }),
      'workspaces.current.plugin.upload.pkg.post': (input: { body: { pkg: File } }) =>
        requests.upload(input.body.pkg, false),
      'workspaces.current.plugin.upload.bundle.post': (input: { body: { bundle: File } }) =>
        requests.upload(input.body.bundle, true),
    }),
  }
})

function renderEmpty({
  cloudSandbox = false,
  isFiltering = false,
  permissionKeys = ['plugin.install'],
  restricted = false,
}: {
  cloudSandbox?: boolean
  isFiltering?: boolean
  permissionKeys?: string[]
  restricted?: boolean
} = {}) {
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  const onUrlUpdate = vi.fn()
  renderWithConsoleQuery(
    <QueryTestingAdapter onUrlUpdate={onUrlUpdate}>
      <EmptyWithInstallers isFiltering={isFiltering} />
    </QueryTestingAdapter>,
    {
      features: {
        plugin_github_install_enabled: !cloudSandbox,
        plugin_local_package_install_enabled: !cloudSandbox,
      },
      queryClient,
      workspacePermissionKeys: permissionKeys,
      systemFeatures: {
        deployment_edition: cloudSandbox ? 'CLOUD' : 'COMMUNITY',
        rbac_enabled: true,
        enable_marketplace: false,
        plugin_installation_permission: {
          plugin_installation_scope: 'all',
          restrict_to_marketplace_only: restricted,
        },
      },
    },
  )
  return onUrlUpdate
}

const getFileInput = () => document.querySelector<HTMLInputElement>('input[type="file"]')!
const createFile = (name: string) =>
  new File(['package'], name, { type: 'application/octet-stream' })

beforeEach(() => {
  // These existing scenarios cancel before uploading finishes. Keep the transport
  // pending so the real upload view and its close action own the interaction.
  requests.upload.mockReset().mockReturnValue(new Promise(() => {}))
})

it.each([
  { isFiltering: false, text: 'plugin.list.noInstalled' },
  { isFiltering: true, text: 'plugin.list.notFound' },
])('says $text when filtering is $isFiltering', ({ isFiltering, text }) => {
  renderEmpty({ isFiltering })
  expect(screen.getByText(text)).toBeInTheDocument()
})

it.each([
  { restricted: false, methods: ['github', 'local'] },
  { restricted: true, methods: [] },
])('offers $methods with restricted=$restricted', ({ restricted, methods }) => {
  renderEmpty({ restricted })
  expect(screen.queryAllByRole('button').map((button) => button.textContent)).toEqual(
    methods.map((method) => `plugin.source.${method}`),
  )
})

it('hides installation actions and ignores file changes without install permission', () => {
  renderEmpty({ permissionKeys: [] })
  expect(screen.queryAllByRole('button')).toHaveLength(0)
  fireEvent.change(getFileInput(), { target: { files: [createFile('blocked.difypkg')] } })
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(requests.upload).not.toHaveBeenCalled()
})

it('opens pricing from the Cloud upgrade button without activating the GitHub dialog trigger', async () => {
  const user = userEvent.setup()
  const onUrlUpdate = renderEmpty({ cloudSandbox: true })
  await user.click(
    screen.getByRole('button', { name: 'plugin.source.github billing.upgradeBtn.encourageShort' }),
  )
  await waitFor(() =>
    expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing')).toBe('open'),
  )
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(getFileInput()).toBeDisabled()
})

it('opens, closes, and reopens the real GitHub installer', async () => {
  const user = userEvent.setup()
  renderEmpty()
  await user.click(screen.getByRole('button', { name: 'plugin.source.github' }))
  const dialog = await screen.findByRole('dialog', {
    name: 'plugin.installFromGitHub.installPlugin',
  })
  expect(within(dialog).getByRole('textbox')).toHaveValue('')
  await user.click(within(dialog).getByRole('button', { name: 'plugin.installModal.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await user.click(screen.getByRole('button', { name: 'plugin.source.github' }))
  expect(
    await screen.findByRole('dialog', { name: 'plugin.installFromGitHub.installPlugin' }),
  ).toBeInTheDocument()
})

it('opens the file picker for supported plugin and bundle files', async () => {
  const user = userEvent.setup()
  renderEmpty()
  const input = getFileInput()
  const clickSpy = vi.spyOn(input, 'click')
  await user.click(screen.getByRole('button', { name: 'plugin.source.local' }))
  expect(clickSpy).toHaveBeenCalledOnce()
  expect(input).toHaveAttribute('accept', '.difypkg,.difybndl')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  clickSpy.mockRestore()
})

it('uploads the selected package and accepts a new bundle after closing', async () => {
  const user = userEvent.setup()
  renderEmpty()
  const file = createFile('my-plugin.difypkg')
  await user.upload(getFileInput(), file)
  const dialog = await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' })
  expect(within(dialog).getByText(/plugin.installModal.uploadingPackage/)).toHaveTextContent(
    file.name,
  )
  expect(requests.upload).toHaveBeenCalledWith(file, false)
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

  const bundle = createFile('my-bundle.difybndl')
  await user.upload(getFileInput(), bundle)
  const reopened = await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' })
  expect(within(reopened).getByText(/plugin.installModal.uploadingPackage/)).toHaveTextContent(
    bundle.name,
  )
  expect(requests.upload).toHaveBeenLastCalledWith(bundle, true)
})

it('does not open an installer when file selection is cancelled', () => {
  renderEmpty()
  fireEvent.change(getFileInput(), { target: { files: [] } })
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(requests.upload).not.toHaveBeenCalled()
})
