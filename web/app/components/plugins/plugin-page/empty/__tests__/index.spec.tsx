import type { ComponentProps } from 'react'
import type { FilterState } from '../../filter-management'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient, renderWithConsoleQuery } from '@/test/console/query-data'
import { createInstalledPluginFixture } from '@/test/fixtures/plugin'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import { PluginPageContext } from '../../context'
import Empty from '../index'

const requests = vi.hoisted(() => ({ list: vi.fn(), upload: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.get': requests.list,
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
  filters = {},
  cloudSandbox = false,
  restricted = false,
  ...props
}: Partial<ComponentProps<typeof Empty>> & {
  filters?: Partial<FilterState>
  cloudSandbox?: boolean
  restricted?: boolean
} = {}) {
  const initialFilters: FilterState = { categories: [], tags: [], searchQuery: '', ...filters }
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  const onUrlUpdate = vi.fn()
  renderWithConsoleQuery(
    <QueryTestingAdapter onUrlUpdate={onUrlUpdate}>
      <ContextSelectorProvider
        context={PluginPageContext}
        value={{
          selectedItem: undefined,
          setSelectedItem: () => {},
          filters: initialFilters,
          setFilters: () => {},
        }}
      >
        <Empty {...props} />
      </ContextSelectorProvider>
    </QueryTestingAdapter>,
    {
      features: {
        plugin_github_install_enabled: !cloudSandbox,
        plugin_local_package_install_enabled: !cloudSandbox,
      },
      queryClient,
      workspacePermissionKeys: ['plugin.install'],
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
  requests.list.mockReset().mockResolvedValue({ plugins: [], total: 0 })
  // These existing scenarios cancel before uploading finishes. Keep the transport
  // pending so the real upload view and its close action own the interaction.
  requests.upload.mockReset().mockReturnValue(new Promise(() => {}))
})

it('shows the no-installed message even when filters are active', async () => {
  renderEmpty({ filters: { categories: ['model'], searchQuery: 'test' } })
  expect(await screen.findByText('plugin.list.noInstalled')).toBeInTheDocument()
  expect(screen.queryByText('plugin.list.notFound')).not.toBeInTheDocument()
})

it.each([{ categories: ['model'] }, { tags: ['tag1'] }, { searchQuery: 'test query' }])(
  'shows no results for an installed list filtered by %o',
  async (filters) => {
    requests.list.mockResolvedValue({ plugins: [createInstalledPluginFixture()], total: 1 })
    renderEmpty({ filters })
    expect(await screen.findByText('plugin.list.notFound')).toBeInTheDocument()
    expect(screen.queryByText('plugin.list.noInstalled')).not.toBeInTheDocument()
  },
)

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
  renderEmpty({ canInstall: false })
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
