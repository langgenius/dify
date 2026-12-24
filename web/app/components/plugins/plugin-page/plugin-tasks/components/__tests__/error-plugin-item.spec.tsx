import type { PluginInfoFromMarketPlace } from '@dify/contracts/marketplace'
import type { PluginStatus } from '@/app/components/plugins/types'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  PermissionType,
  PluginCategoryEnum,
  PluginSource,
  TaskStatus,
} from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { fetchMarketplacePluginDetail } from '@/features/marketplace/lookups'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createPluginDeclarationFixture } from '@/test/fixtures/plugin'
import ErrorPluginItem from '../error-plugin-item'

const { install, refresh } = vi.hoisted(() => ({ install: vi.fn(), refresh: vi.fn() }))
vi.mock('@/features/marketplace/lookups', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/marketplace/lookups')>()),
  fetchMarketplacePluginDetail: vi.fn(),
}))
vi.mock('@/app/components/plugins/install-plugin/hooks/use-refresh-plugin-list', () => ({
  default: () => ({ refreshPluginList: refresh }),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': async () => ({ plugins: [] }),
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
      'workspaces.current.plugin.marketplace.pkg.get': async () => ({
        manifest: createPluginDeclarationFixture(),
      }),
      'workspaces.current.plugin.install.marketplace.post': install,
    }),
  }
})

const mockFetch = vi.mocked(fetchMarketplacePluginDetail)
const mockGetIconUrl = vi.fn((icon: string) => `https://icons/${icon}`)

function createMarketplaceResponse(identifier: string, version: string) {
  return {
    data: {
      plugin: {
        category: PluginCategoryEnum.tool,
        latest_package_identifier: identifier,
        latest_version: version,
      } satisfies PluginInfoFromMarketPlace,
      version: { version },
    },
  }
}

const createPlugin = (overrides: Partial<PluginStatus> = {}): PluginStatus => ({
  plugin_unique_identifier: 'org/plugin:1.0.0',
  plugin_id: 'org/plugin',
  source: PluginSource.marketplace,
  status: TaskStatus.failed,
  message: '',
  icon: 'icon.png',
  labels: { en_US: 'Test Plugin' },
  taskId: 'task-1',
  ...overrides,
})

describe('ErrorPluginItem', () => {
  const renderError = (
    overrides: Partial<PluginStatus> = {},
    installPolicy: PermissionType = PermissionType.everyone,
    features: ConsoleQueryTestOptions['features'] = { plugin_github_install_enabled: true },
  ) => {
    const onClear = vi.fn()
    renderWithConsoleQuery(
      <ErrorPluginItem
        plugin={createPlugin(overrides)}
        getIconUrl={mockGetIconUrl}
        language="en_US"
        onClear={onClear}
      />,
      {
        features,
        pluginPolicy: {
          install_permission: installPolicy,
          debug_permission: PermissionType.everyone,
        },
        currentWorkspace: { role: 'editor' },
        systemFeatures: { enable_marketplace: true, rbac_enabled: false },
        workspacePermissionKeys: ['plugin.install'],
      },
    )
    return { onClear }
  }
  const retry = () => screen.getByRole('button', { name: 'plugin.task.installFromMarketplace' })

  beforeEach(() => {
    vi.clearAllMocks()
    mockFetch.mockResolvedValue(createMarketplaceResponse('org/plugin:2.0.0', '2.0.0'))
    install.mockResolvedValue({ all_installed: true, task_id: '' })
  })

  it.each([
    [PluginSource.marketplace, 'org/plugin', 'marketplace', 'plugin.task.installFromMarketplace'],
    [PluginSource.github, 'org/plugin', 'github', 'plugin.task.installFromGithub'],
    [
      PluginSource.github,
      'https://github.com/user/repo',
      'github',
      'plugin.task.installFromGithub',
    ],
  ] as const)(
    'derives the error and retry action from %s, not the id %s',
    (source, plugin_id, message, action) => {
      renderError({ source, plugin_id })
      expect(screen.getByText('Test Plugin')).toBeInTheDocument()
      expect(screen.getByText(`plugin.task.errorMsg.${message}`)).toBeInTheDocument()
      expect(screen.getByRole('button', { name: action })).toBeInTheDocument()
    },
  )

  it.each([
    [PluginSource.local, 'my-github-plugin'],
    [PluginSource.debugging, 'remote-plugin'],
  ] as const)(
    'shows the unknown error without a retry action for %s, not the id %s',
    (source, plugin_id) => {
      renderError({ source, plugin_id })
      expect(screen.getByText('Test Plugin')).toBeInTheDocument()
      expect(screen.getByText('plugin.task.errorMsg.unknown')).toBeInTheDocument()
      expect(
        screen.queryByRole('button', { name: /plugin.task.installFrom/ }),
      ).not.toBeInTheDocument()
    },
  )

  it('offers no retry action to a member the workspace policy excludes', () => {
    renderError({}, PermissionType.admin)
    expect(screen.getByText('plugin.task.errorMsg.marketplace')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'plugin.task.installFromMarketplace' }),
    ).not.toBeInTheDocument()
  })

  it('shows the server error and lets the user clear the failed task', async () => {
    const user = userEvent.setup()
    const { onClear } = renderError({ message: 'Custom error occurred' })
    expect(screen.getByText('Custom error occurred')).toBeInTheDocument()
    expect(screen.queryByText('plugin.task.errorMsg.marketplace')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Clear Test Plugin' }))
    expect(onClear).toHaveBeenCalledOnce()
  })

  it('opens the latest marketplace version and cancels without clearing the error', async () => {
    const user = userEvent.setup()
    const { onClear } = renderError()
    await user.click(retry())
    await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' })
    expect(mockFetch).toHaveBeenCalledExactlyOnceWith({ org: 'org', name: 'plugin' })
    expect(screen.getByText('2.0.0')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(onClear).not.toHaveBeenCalled()
    expect(install).not.toHaveBeenCalled()
  })

  it('installs the latest version before clearing the completed error item', async () => {
    const user = userEvent.setup()
    const { onClear } = renderError()
    await user.click(retry())
    await user.click(await screen.findByRole('button', { name: 'plugin.installModal.install' }))
    await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
    expect(install).toHaveBeenCalledExactlyOnceWith({
      body: { plugin_unique_identifiers: ['org/plugin:2.0.0'] },
    })
    expect(onClear).not.toHaveBeenCalled()
    await user.click(screen.getByText('common.operation.close'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(onClear).toHaveBeenCalledOnce()
  })

  it('reports a marketplace lookup failure and keeps the failed task retryable', async () => {
    const user = userEvent.setup()
    const errorToast = vi.spyOn(toast, 'error')
    mockFetch.mockRejectedValueOnce(
      createHttpError(
        { status: 503, statusText: '', headers: new Headers() },
        { message: 'Marketplace unavailable' },
      ),
    )
    const { onClear } = renderError()
    await user.click(retry())
    await waitFor(() => expect(retry()).toBeEnabled())
    expect(errorToast).toHaveBeenCalledExactlyOnceWith('Marketplace unavailable')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(onClear).not.toHaveBeenCalled()
    await user.click(retry())
    await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' })
    expect(mockFetch).toHaveBeenCalledTimes(2)
  })

  it('does not request an invalid marketplace identifier', async () => {
    const user = userEvent.setup()
    renderError({ plugin_id: 'single-part' })
    await user.click(retry())
    expect(mockFetch).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('opens the GitHub installer for a failed GitHub task and keeps the task', async () => {
    const user = userEvent.setup()
    const { onClear } = renderError({ source: PluginSource.github })
    await user.click(screen.getByRole('button', { name: 'plugin.task.installFromGithub' }))
    const dialog = await screen.findByRole('dialog', {
      name: 'plugin.installFromGitHub.installPlugin',
    })
    expect(
      within(dialog).getByRole('textbox', { name: 'plugin.installFromGitHub.gitHubRepo' }),
    ).toHaveValue('')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(onClear).not.toHaveBeenCalled()
  })

  it.each([
    {
      name: 'the workspace policy excludes the member',
      policy: PermissionType.admin,
      github: true,
    },
    { name: 'GitHub installs are off', policy: PermissionType.everyone, github: false },
  ])('offers no GitHub install when $name', ({ policy, github }) => {
    renderError({ source: PluginSource.github }, policy, { plugin_github_install_enabled: github })
    expect(screen.getByText('plugin.task.errorMsg.github')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /plugin.task.installFromGithub/ }),
    ).not.toBeInTheDocument()
  })
})
