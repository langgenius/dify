import type { ComponentProps, ReactElement } from 'react'
import {
  act,
  fireEvent,
  render as renderWithoutRouter,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleQuery } from '@/service/console'
import {
  createProviderSummaryFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createPluginDeclarationFixture, createPluginEntity } from '@/test/fixtures/plugin'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { renderWithNuqs as renderWithNuqsWithoutRouter } from '@/test/nuqs-testing'
import IntegrationsPage from '../index'

const testNavigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, testNavigation)
const renderWithNuqs = createRouterTestRenderer(renderWithNuqsWithoutRouter, testNavigation)

const api = vi.hoisted(() => ({
  workspace: vi.fn(),
  tasks: vi.fn(),
  manifest:
    vi.fn<typeof import('@/features/marketplace/lookups').fetchMarketplacePluginByIdentifier>(),
  upload: vi.fn<(file: File, isBundle: boolean) => Promise<unknown>>(),
  permission:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.plugin.permission.fetch.get
    >(),
  savePermission:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.plugin.permission.change.post
    >(),
  category:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.plugin.byCategory.list.get
    >(),
  autoUpgrade:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.plugin.autoUpgrade.fetch.get
    >(),
  saveAutoUpgrade:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.plugin.autoUpgrade.change.post
    >(),
  debug:
    vi.fn<
      typeof import('@/service/console').consoleClient.workspaces.current.plugin.debuggingKey.get
    >(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.upload.pkg.post': (input: { body: { pkg: File } }) =>
        api.upload(input.body.pkg, false),
      'workspaces.current.plugin.upload.bundle.post': (input: { body: { bundle: File } }) =>
        api.upload(input.body.bundle, true),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.byCategory.list.get': api.category,
      'workspaces.current.plugin.list.installations.ids.post': async () => ({ plugins: [] }),
      'workspaces.current.plugin.list.get': async () => ({ plugins: [], total: 0 }),
      'workspaces.current.plugin.installedIds.get': async () => ({ plugin_ids: [] }),
      'auth.plugin.datasource.list.get': async () => ({ result: [] }),
      'apiBasedExtension.get': async () => [],
      'fileScan.providers.get': async () => ({ data: [] }),
      'fileScan.providerTypes.get': async () => ({ data: [] }),
      'workspaces.current.toolProviders.get': async () => [],
      'workspaces.current.tools.api.get': async () => [],
      'workspaces.current.tools.workflow.get': async () => [],
      'workspaces.current.plugin.debuggingKey.get': api.debug,
      'workspaces.current.plugin.marketplace.pkg.get': async () => ({
        manifest: { ...createPluginEntity().declaration, category: PluginCategoryEnum.trigger },
      }),
      'workspaces.current.summary.get': api.workspace,
      'workspaces.current.plugin.tasks.get': api.tasks,
      'workspaces.current.plugin.permission.fetch.get': api.permission,
      'workspaces.current.plugin.autoUpgrade.fetch.get': api.autoUpgrade,
      'workspaces.current.plugin.permission.change.post': api.savePermission,
      'workspaces.current.plugin.autoUpgrade.change.post': api.saveAutoUpgrade,
    }),
  }
})
vi.mock('@/features/marketplace/lookups', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/marketplace/lookups')>()),
  fetchMarketplacePluginByIdentifier: api.manifest,
}))
vi.mock('@/service/marketplace', async (importOriginal) => {
  const { withMarketplaceResponses } = await import('@/test/marketplace-service')
  return withMarketplaceResponses(await importOriginal(), {
    collectionPlugins: async () => ({ data: { plugins: [] } }),
    collections: async () => ({ data: { collections: [] } }),
    searchAdvanced: async ({ params }) => {
      if (params.kind === 'plugins') return { data: { plugins: [], total: 0 } }
      throw new Error(`Unexpected marketplace search: ${params.kind}`)
    },
  })
})

const permissions = [
  'plugin.install',
  'plugin.debug',
  'plugin.plugin_preferences',
  'tool.manage',
  'mcp.manage',
  'api_extension.manage',
]
const models = [
  createProviderSummaryFixture({
    provider: 'openai',
    label: { en_US: 'OpenAI' },
    is_configured: false,
    custom_configuration: { status: 'no-configure' },
  }),
  createProviderSummaryFixture({
    provider: 'anthropic',
    label: { en_US: 'Anthropic' },
    is_configured: false,
    custom_configuration: { status: 'no-configure' },
  }),
]
const defaultUpgrade = {
  strategy_setting: 'fix_only' as const,
  upgrade_time_of_day: 0,
  upgrade_mode: 'all' as const,
  exclude_plugins: [],
  include_plugins: [],
}

beforeEach(() => {
  testNavigation.router.push.mockReset()
  api.manifest.mockReset().mockResolvedValue({
    data: {
      plugin: {
        plugin_unique_identifier: 'test/trigger:1.0.0@package',
        name: 'trigger',
        org: 'test',
        icon: 'icon.svg',
        label: { ...createPluginDeclarationFixture().label, en_US: 'Trigger Package' },
        category: PluginCategoryEnum.trigger,
        version: '1.0.0',
        latest_version: '1.0.0',
        brief: createPluginDeclarationFixture().description,
        introduction: '',
        verified: true,
        install_count: 10,
        badges: [],
        verification: { authorized_category: 'community' },
        from: 'marketplace',
      },
      version: { version: '1.0.0' },
    },
  })
  api.workspace.mockReset().mockResolvedValue({
    id: 'workspace-1',
    name: 'Workspace',
    plan: null,
    role: 'owner',
    credits: null,
  })
  api.tasks.mockReset().mockResolvedValue({ tasks: [] })
  api.upload.mockReset().mockReturnValue(new Promise(() => {}))
  api.permission
    .mockReset()
    .mockResolvedValue({ install_permission: 'everyone', debug_permission: 'everyone' })
  api.savePermission.mockReset().mockResolvedValue({ success: true })
  api.category.mockReset().mockResolvedValue({ builtin_tools: [], plugins: [], has_more: false })
  api.autoUpgrade.mockReset().mockImplementation(async ({ query }) => ({
    category: query.category,
    auto_upgrade: defaultUpgrade,
  }))
  api.saveAutoUpgrade.mockReset().mockResolvedValue({ success: true })
  api.debug.mockReset().mockResolvedValue({ key: 'test-debug-key', host: 'localhost', port: 5003 })
  document.title = ''
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function renderPage({
  props = {},
  searchParams = {},
  workspacePermissionKeys = permissions,
  rbacEnabled = true,
  restrictLocalPackages = false,
  localPackageEnabled = true,
  fileScanEnabled = false,
  marketplaceEnabled = true,
  currentWorkspace,
  ui,
}: {
  props?: ComponentProps<typeof IntegrationsPage>
  searchParams?: Record<string, string>
  workspacePermissionKeys?: string[]
  rbacEnabled?: boolean
  restrictLocalPackages?: boolean
  localPackageEnabled?: boolean
  fileScanEnabled?: boolean
  marketplaceEnabled?: boolean
  currentWorkspace?: null
  ui?: ReactElement
} = {}) {
  const { wrapper: QueryProvider, queryClient } = createConsoleQueryWrapper({
    workspacePermissionKeys,
    currentWorkspace,
    pluginPolicy: null,
    features: {
      enable_file_scan: fileScanEnabled,
      plugin_local_package_install_enabled: localPackageEnabled,
      plugin_debug_enabled: true,
    },
    systemFeatures: {
      rbac_enabled: rbacEnabled,
      enable_marketplace: marketplaceEnabled,
      plugin_installation_permission: { restrict_to_marketplace_only: restrictLocalPackages },
    },
  })
  seedModelProviderQueries(queryClient)
  queryClient.setQueryData(consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(), {
    data: models,
    plugins: {},
  })
  const renderOwner = (content: ReactElement) => <QueryProvider>{content}</QueryProvider>
  const view = renderWithNuqs(renderOwner(ui ?? <IntegrationsPage {...props} />), {
    searchParams,
    hasMemory: true,
  })
  return {
    ...view,
    queryClient,
    rerender: (content: ReactElement) => view.rerender(renderOwner(content)),
  }
}
function expectMarketplaceLink(link: HTMLElement, path: string) {
  const url = new URL(link.getAttribute('href')!, window.location.origin)
  expect(url.pathname).toBe(path)
  expect(link).toHaveAttribute('target', '_blank')
  expect(link).toHaveAttribute('rel', 'noopener noreferrer')
}
function SettingsIntegrations() {
  const [section, setSection] =
    useState<ComponentProps<typeof IntegrationsPage>['section']>('provider')
  return <IntegrationsPage section={section} onSectionChange={setSection} />
}

it('defaults to models and preserves a real model search across section navigation', async () => {
  const user = userEvent.setup()
  renderPage({ ui: <SettingsIntegrations /> })
  expect(screen.getByRole('heading', { name: 'navigation.settings.provider' })).toBeInTheDocument()
  expect(screen.getByText('OpenAI')).toBeInTheDocument()
  expect(screen.getByText('Anthropic')).toBeInTheDocument()
  await user.type(screen.getByRole('searchbox', { name: 'common.operation.search' }), 'OpenAI')
  await waitFor(() => expect(screen.queryByText('Anthropic')).not.toBeInTheDocument())
  const navigation = screen.getByRole('navigation', { name: 'navigation.settings.integrations' })
  await user.click(
    within(navigation).getByRole('button', { name: 'navigation.settings.dataSource' }),
  )
  expect(
    screen.getByRole('heading', { name: 'navigation.settings.dataSource' }),
  ).toBeInTheDocument()
  await user.click(within(navigation).getByRole('button', { name: 'navigation.settings.provider' }))
  expect(screen.getByRole('searchbox', { name: 'common.operation.search' })).toHaveValue('OpenAI')
  expect(screen.getByText('OpenAI')).toBeInTheDocument()
  expect(screen.queryByText('Anthropic')).not.toBeInTheDocument()
})

it('offers the malware scanners section after custom endpoints when the feature is on', async () => {
  const user = userEvent.setup()
  renderPage({ fileScanEnabled: true, ui: <SettingsIntegrations /> })
  const navigation = screen.getByRole('navigation', { name: 'navigation.settings.integrations' })
  const items = within(navigation)
    .getAllByRole('button')
    .map((item) => item.textContent)
  expect(items.indexOf('fileScan.settings.title')).toBe(
    items.indexOf('navigation.settings.customEndpoint') + 1,
  )

  await user.click(within(navigation).getByRole('button', { name: 'fileScan.settings.title' }))

  expect(screen.getByRole('heading', { name: 'fileScan.settings.title' })).toBeInTheDocument()
  expect(screen.getByText('fileScan.settings.description')).toBeInTheDocument()
  expect(await screen.findByText('fileScan.scanner.empty')).toBeInTheDocument()
})

it('hides the malware scanners section and falls back to models when the feature is off', () => {
  renderPage({ props: { section: 'file-scan' } })
  const navigation = screen.getByRole('navigation', { name: 'navigation.settings.integrations' })

  expect(
    within(navigation).queryByRole('button', { name: 'fileScan.settings.title' }),
  ).not.toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'navigation.settings.provider' })).toBeInTheDocument()
  expect(screen.queryByText('fileScan.scanner.empty')).not.toBeInTheDocument()
})

const mockCompactViewport = () => {
  const matchMedia = vi.spyOn(window, 'matchMedia').mockImplementation(
    (query) =>
      ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      }) as unknown as MediaQueryList,
  )
  onTestFinished(() => matchMedia.mockRestore())
}

it('shows tools directly in compact navigation and closes on selecting any or the active section', async () => {
  const user = userEvent.setup()
  mockCompactViewport()
  renderPage({ ui: <SettingsIntegrations /> })

  await user.click(
    screen.getByRole('button', {
      name: 'navigation.mainNav.integrations / navigation.settings.provider',
    }),
  )
  const drawer = await screen.findByRole('dialog', { name: 'navigation.mainNav.integrations' })
  const toolsGroup = within(drawer).getByRole('group', { name: 'navigation.menus.tools' })
  expect(
    within(toolsGroup).getByRole('button', { name: 'navigation.toolsPage.toolPlugin' }),
  ).toBeInTheDocument()
  expect(within(toolsGroup).getByRole('button', { name: 'MCP' })).toBeInTheDocument()
  expect(
    within(toolsGroup).getByRole('button', { name: 'navigation.common.workflowAsTool' }),
  ).toBeInTheDocument()
  expect(
    within(toolsGroup).getByRole('button', { name: 'navigation.settings.swaggerAPIAsTool' }),
  ).toBeInTheDocument()

  await user.click(within(toolsGroup).getByRole('button', { name: 'MCP' }))
  await waitFor(() =>
    expect(
      screen.queryByRole('dialog', { name: 'navigation.mainNav.integrations' }),
    ).not.toBeInTheDocument(),
  )
  expect(screen.getByRole('heading', { name: 'MCP' })).toBeInTheDocument()

  const updatedBreadcrumb = screen.getByRole('button', {
    name: 'navigation.mainNav.integrations / MCP',
  })
  await user.click(updatedBreadcrumb)
  const reopenedDrawer = await screen.findByRole('dialog', {
    name: 'navigation.mainNav.integrations',
  })
  await user.click(within(reopenedDrawer).getByRole('button', { name: 'MCP' }))
  await waitFor(() =>
    expect(
      screen.queryByRole('dialog', { name: 'navigation.mainNav.integrations' }),
    ).not.toBeInTheDocument(),
  )
})

it('mounts compact install, debug, and permission actions in the mobile bar without duplicates', async () => {
  const user = userEvent.setup()
  mockCompactViewport()
  renderPage({ props: { section: 'trigger' }, rbacEnabled: false })

  const installButtons = await screen.findAllByRole('button', { name: 'plugin.installAction' })
  expect(installButtons).toHaveLength(1)
  const debugButtons = await screen.findAllByRole('button', { name: 'plugin.debugInfo.title' })
  expect(debugButtons).toHaveLength(1)
  expect(screen.getAllByRole('button', { name: 'plugin.privilege.permissions' })).toHaveLength(1)

  await user.click(debugButtons[0]!)
  const debugDialog = screen.getByRole('dialog', { name: 'plugin.debugInfo.title' })
  expect(within(debugDialog).getByText('localhost:5003')).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'plugin.privilege.permissions' }))
  expect(screen.getByRole('dialog', { name: 'plugin.privilege.permissions' })).toBeInTheDocument()

  await user.click(installButtons[0]!)
  expect(screen.getByRole('menuitem', { name: 'plugin.source.marketplace' })).toBeInTheDocument()
})

it('preserves the host title in settings and updates it for route navigation', () => {
  document.title = 'Workspace settings - Dify'
  const view = renderPage()
  expect(document.title).toBe('Workspace settings - Dify')
  view.rerender(<IntegrationsPage section="provider" syncDocumentTitle />)
  expect(document.title).toBe(
    'navigation.settings.provider · navigation.mainNav.integrations - Dify',
  )
  view.rerender(<IntegrationsPage section="data-source" syncDocumentTitle />)
  expect(document.title).toBe(
    'navigation.settings.dataSource · navigation.mainNav.integrations - Dify',
  )
})

it('honors a legacy category-only MCP URL and the explicit route section takes precedence', async () => {
  const user = userEvent.setup()
  const view = renderPage({ searchParams: { category: 'mcp' } })
  expect(screen.getByRole('heading', { name: 'MCP' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'MCP' })).toHaveAttribute('aria-current', 'page')
  await user.click(await screen.findByRole('button', { name: 'tools.mcp.create.cardTitle' }))
  expect(await screen.findByRole('dialog', { name: 'tools.mcp.modal.title' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'tools.mcp.modal.cancel' }))
  view.rerender(<IntegrationsPage section="custom-tool" />)
  expect(
    screen.getByRole('heading', { name: 'navigation.settings.swaggerAPIAsTool' }),
  ).toBeInTheDocument()
  expect(
    screen.getByRole('link', { name: 'navigation.settings.swaggerAPIAsTool' }),
  ).toHaveAttribute('aria-current', 'page')
  expect(
    screen.getByRole('link', { name: 'navigation.settings.swaggerAPIAsTool' }),
  ).toHaveAttribute('href', '/integrations/tools/api')
})

it('expands tools in the same render that enters a tool section and keeps them expanded after leaving', () => {
  const view = renderPage({ props: { section: 'provider' } })
  const tools = screen.getByRole('button', { name: 'navigation.menus.tools' })
  expect(tools).toHaveAttribute('aria-expanded', 'false')

  view.rerender(<IntegrationsPage section="mcp" />)
  expect(tools).toHaveAttribute('aria-expanded', 'true')

  view.rerender(<IntegrationsPage section="data-source" />)
  expect(tools).toHaveAttribute('aria-expanded', 'true')
})

it('keeps tools expanded while visiting models and changes to tools only when opening the disclosure', async () => {
  const user = userEvent.setup()
  renderPage({ ui: <SettingsIntegrations /> })
  const tools = screen.getByRole('button', { name: 'navigation.menus.tools' })
  await user.click(tools)
  expect(
    await screen.findByRole('heading', { name: 'navigation.toolsPage.toolPlugin' }),
  ).toBeInTheDocument()
  expect(tools).toHaveAttribute('aria-expanded', 'true')
  const navigation = screen.getByRole('navigation', { name: 'navigation.settings.integrations' })
  await user.click(within(navigation).getByRole('button', { name: 'navigation.settings.provider' }))
  expect(tools).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('heading', { name: 'navigation.settings.provider' })).toBeInTheDocument()
  await user.click(tools)
  expect(tools).toHaveAttribute('aria-expanded', 'false')
  expect(screen.getByRole('heading', { name: 'navigation.settings.provider' })).toBeInTheDocument()
  expect(within(navigation).queryByRole('button', { name: 'MCP' })).not.toBeInTheDocument()
})

it('opens the built-in tools route from the parent tools disclosure', async () => {
  const user = userEvent.setup()
  renderPage()
  await user.click(screen.getByRole('button', { name: 'navigation.menus.tools' }))
  expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith('/integrations/tools/built-in')
})

it.each([
  ['builtin', 'tool', 'navigation.toolsPage.toolPlugin'],
  ['trigger', 'trigger', 'plugin.categorySingle.trigger'],
  ['extension', 'extension', 'plugin.categorySingle.extension'],
  ['agent-strategy', 'agent-strategy', 'plugin.categorySingle.agent'],
] as const)('loads the %s plugin category from the URL', async (section, category, heading) => {
  renderPage({ searchParams: { section } })
  expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument()
  await waitFor(() =>
    expect(api.category).toHaveBeenCalledWith(expect.objectContaining({ params: { category } })),
  )
  expect(screen.getByRole('link', { name: heading })).toHaveAttribute('aria-current', 'page')
})

it.each([
  ['provider', '/plugins/model'],
  ['data-source', '/plugins/datasource'],
] as const)('links the %s section to its marketplace category', async (section, path) => {
  renderPage({ props: { section } })
  const link = await screen.findByRole('link', {
    name: 'plugin.marketplace.difyMarketplace common.operation.opensInNewTab',
  })
  expectMarketplaceLink(link, path)
})

it.each([
  ['provider', '/plugins/model'],
  ['mcp', '/plugins/tool'],
  ['trigger', '/plugins/trigger'],
] as const)(
  'links the install menu to the marketplace category of the %s section',
  async (section, path) => {
    const user = userEvent.setup()
    renderPage({ props: { section } })
    await user.click(await screen.findByRole('button', { name: 'plugin.installAction' }))
    expectMarketplaceLink(screen.getByRole('menuitem', { name: 'plugin.source.marketplace' }), path)
  },
)

it('saves category-specific automatic update settings from the toolbar', async () => {
  const user = userEvent.setup()
  renderPage({ props: { section: 'trigger' } })
  await user.click(await screen.findByRole('button', { name: /plugin.autoUpdate.autoUpdate/ }))
  const dialog = screen.getByRole('dialog', { name: 'plugin.autoUpdate.autoUpdateSettings' })
  await user.click(
    within(dialog).getByRole('radio', { name: 'plugin.autoUpdate.strategy.disabled.name' }),
  )
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))
  await waitFor(() =>
    expect(api.saveAutoUpgrade).toHaveBeenCalledWith({
      body: expect.objectContaining({
        category: 'trigger',
        auto_upgrade: expect.objectContaining({ strategy_setting: 'disabled' }),
      }),
    }),
  )
  await waitFor(() =>
    expect(
      screen.queryByRole('dialog', { name: 'plugin.autoUpdate.autoUpdateSettings' }),
    ).not.toBeInTheDocument(),
  )
})

it('omits Marketplace from the install menu when the deployment disables it', async () => {
  const user = userEvent.setup()
  renderPage({ props: { section: 'data-source' }, marketplaceEnabled: false })
  await user.click(await screen.findByRole('button', { name: 'plugin.installAction' }))
  expect(screen.getByRole('menuitem', { name: 'plugin.source.local' })).toBeInTheDocument()
  expect(
    screen.queryByRole('menuitem', { name: 'plugin.source.marketplace' }),
  ).not.toBeInTheDocument()
})

it('shows a real remote debug connection from the sidebar', async () => {
  const user = userEvent.setup()
  renderPage({ props: { section: 'data-source' } })
  await user.click(await screen.findByRole('button', { name: 'plugin.debugInfo.title' }))
  const dialog = screen.getByRole('dialog', { name: 'plugin.debugInfo.title' })
  expect(within(dialog).getByText('localhost:5003')).toBeInTheDocument()
  expect(
    within(dialog).getByRole('link', {
      name: 'plugin.debugInfo.viewDocs common.operation.opensInNewTab',
    }),
  ).toHaveAttribute('href', expect.stringContaining('remote-debug-a-plugin'))
})

it('shows the progress of an update to a member who may update but not install', async () => {
  api.tasks.mockResolvedValue({
    tasks: [
      {
        id: 'task-1',
        created_at: '',
        updated_at: '',
        status: 'running',
        total_plugins: 1,
        completed_plugins: 0,
        plugins: [
          {
            plugin_unique_identifier: 'test/trigger:2.0.0@package',
            plugin_id: 'test/trigger',
            source: 'marketplace',
            status: 'running',
            message: '',
            icon: '',
            labels: { en_US: 'Trigger' },
          },
        ],
      },
    ],
  })
  renderPage({ props: { section: 'trigger' }, workspacePermissionKeys: ['plugin.model_config'] })
  expect(await screen.findByRole('button', { name: 'plugin.task.installing' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'plugin.installAction' })).not.toBeInTheDocument()
})

it('hides install, debug, and settings actions for a reader without requesting debug credentials', async () => {
  renderPage({ props: { section: 'trigger' }, workspacePermissionKeys: [] })
  await screen.findByText('plugin.list.noTriggerFound')
  expect(screen.queryByRole('button', { name: 'plugin.installAction' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'plugin.debugInfo.title' })).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: /plugin.autoUpdate.autoUpdate/ }),
  ).not.toBeInTheDocument()
  expect(
    screen.queryByRole('button', { name: 'plugin.privilege.permissions' }),
  ).not.toBeInTheDocument()
  expect(api.debug).not.toHaveBeenCalled()
})

it('persists legacy permission changes and immediately hides installations when nobody may install', async () => {
  const user = userEvent.setup()
  renderPage({ props: { section: 'trigger' }, rbacEnabled: false })
  await user.click(await screen.findByRole('button', { name: 'plugin.privilege.permissions' }))
  const dialog = screen.getByRole('dialog', { name: 'plugin.privilege.permissions' })
  await user.click(
    within(dialog).getByRole('radio', {
      name: 'plugin.privilege.quickWhoCanInstall: plugin.privilege.noone',
    }),
  )
  await waitFor(() =>
    expect(api.savePermission).toHaveBeenCalledWith({
      body: { install_permission: 'noone', debug_permission: 'everyone' },
    }),
  )
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.close' }))
  expect(screen.queryByRole('button', { name: 'plugin.installAction' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'plugin.privilege.permissions' }))
  expect(
    screen.getByRole('radio', {
      name: 'plugin.privilege.quickWhoCanInstall: plugin.privilege.noone',
    }),
  ).toBeChecked()
})

it('waits for a pending permission save, so the next change keeps the one before it', async () => {
  const user = userEvent.setup()
  const firstSave = createDeferred<Awaited<ReturnType<typeof api.savePermission>>>()
  api.savePermission.mockReturnValueOnce(firstSave.promise)
  renderPage({ props: { section: 'trigger' }, rbacEnabled: false })
  await user.click(await screen.findByRole('button', { name: 'plugin.privilege.permissions' }))
  const dialog = screen.getByRole('dialog', { name: 'plugin.privilege.permissions' })
  const radio = (name: string) => within(dialog).getByRole('radio', { name })

  await user.click(radio('plugin.privilege.quickWhoCanInstall: plugin.privilege.noone'))
  await waitFor(() =>
    expect(radio('plugin.privilege.quickWhoCanDebug: plugin.privilege.admins')).toBeDisabled(),
  )
  // A second change while the first is pending would build on the value before it.
  await user.click(radio('plugin.privilege.quickWhoCanDebug: plugin.privilege.admins'))
  expect(api.savePermission).toHaveBeenCalledTimes(1)

  await act(async () => firstSave.resolve({ result: 'success' } as never))
  await waitFor(() =>
    expect(radio('plugin.privilege.quickWhoCanDebug: plugin.privilege.admins')).toBeEnabled(),
  )
  await user.click(radio('plugin.privilege.quickWhoCanDebug: plugin.privilege.admins'))
  await waitFor(() =>
    expect(api.savePermission).toHaveBeenLastCalledWith({
      body: { install_permission: 'noone', debug_permission: 'admins' },
    }),
  )
})

it('restores the selected legacy permission when saving fails', async () => {
  const user = userEvent.setup()
  api.savePermission.mockRejectedValueOnce(new Error('Unavailable'))
  renderPage({ props: { section: 'trigger' }, rbacEnabled: false })
  await user.click(await screen.findByRole('button', { name: 'plugin.privilege.permissions' }))
  await user.click(
    screen.getByRole('radio', {
      name: 'plugin.privilege.quickWhoCanInstall: plugin.privilege.noone',
    }),
  )
  await waitFor(() =>
    expect(
      screen.getByRole('radio', {
        name: 'plugin.privilege.quickWhoCanInstall: plugin.privilege.everyone',
      }),
    ).toBeChecked(),
  )
  await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  expect(screen.getByRole('button', { name: 'plugin.installAction' })).toBeEnabled()
})

const setupPendingPermissionPackage = () => {
  const permission = createDeferred<Awaited<ReturnType<typeof api.permission>>>()
  api.permission.mockReturnValueOnce(permission.promise)
  const packageId = 'test/trigger:1.0.0@package'
  const view = renderPage({
    props: { section: 'trigger' },
    rbacEnabled: false,
    searchParams: { 'package-ids': JSON.stringify([packageId]) },
  })
  return { permission, packageId, view }
}

it('waits for permission before opening the installer from a marketplace URL when allowed', async () => {
  const user = userEvent.setup()
  const { permission, packageId, view } = setupPendingPermissionPackage()
  await screen.findByText('plugin.list.noTriggerFound')
  expect(api.manifest).not.toHaveBeenCalled()
  expect(view.onUrlUpdate).not.toHaveBeenCalled()
  await act(async () =>
    permission.resolve({
      install_permission: 'everyone',
      debug_permission: 'everyone',
    }),
  )
  const dialog = await screen.findByRole('dialog', {
    name: 'plugin.installModal.installPlugin',
  })
  expect(within(dialog).getByText('Trigger Package')).toBeInTheDocument()
  expect(api.manifest).toHaveBeenCalledWith(packageId)
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await waitFor(() =>
    expect(view.onUrlUpdate.mock.lastCall?.[0].searchParams.has('package-ids')).toBe(false),
  )
})

it('waits for permission and clears a marketplace URL without installing when disallowed', async () => {
  const { permission, view } = setupPendingPermissionPackage()
  await screen.findByText('plugin.list.noTriggerFound')
  expect(api.manifest).not.toHaveBeenCalled()
  expect(view.onUrlUpdate).not.toHaveBeenCalled()
  await act(async () =>
    permission.resolve({
      install_permission: 'noone',
      debug_permission: 'everyone',
    }),
  )
  expect(api.manifest).not.toHaveBeenCalled()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  await waitFor(() =>
    expect(view.onUrlUpdate.mock.lastCall?.[0].searchParams.has('package-ids')).toBe(false),
  )
})

it.each(['trigger', 'provider'] as const)(
  'keeps a marketplace URL in the %s section when the permission request fails and opens it after a retry',
  async (section) => {
    const user = userEvent.setup()
    api.permission.mockRejectedValueOnce(new Error('Unavailable'))
    const view = renderPage({
      props: { section },
      rbacEnabled: false,
      searchParams: { 'package-ids': JSON.stringify(['test/trigger:1.0.0@package']) },
    })
    expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
    expect(api.manifest).not.toHaveBeenCalled()
    expect(view.onUrlUpdate).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(
      await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(view.onUrlUpdate).not.toHaveBeenCalled()
  },
)

it('keeps the retry of a marketplace URL on screen and focused until it has an answer', async () => {
  const user = userEvent.setup()
  const again = createDeferred<Awaited<ReturnType<typeof api.permission>>>()
  api.permission.mockRejectedValueOnce(new Error('Unavailable')).mockReturnValueOnce(again.promise)
  renderPage({
    props: { section: 'trigger' },
    rbacEnabled: false,
    searchParams: { 'package-ids': JSON.stringify(['test/trigger:1.0.0@package']) },
  })
  const retry = await screen.findByRole('button', { name: 'common.operation.retry' })
  await user.click(retry)
  await waitFor(() => expect(api.permission).toHaveBeenCalledTimes(2))
  expect(screen.getByRole('alert')).toBeInTheDocument()
  expect(retry).toHaveFocus()
  expect(retry).toHaveAttribute('aria-disabled', 'true')

  await act(async () => again.reject(new Error('Unavailable')))
  expect(screen.getByRole('alert')).toBeInTheDocument()
  expect(retry).toHaveFocus()
})

it('keeps a marketplace URL when the role that decides on it fails to load', async () => {
  const user = userEvent.setup()
  api.permission.mockResolvedValue({ install_permission: 'admins', debug_permission: 'everyone' })
  api.workspace.mockRejectedValueOnce(new Error('Unavailable'))
  const view = renderPage({
    props: { section: 'trigger' },
    rbacEnabled: false,
    currentWorkspace: null,
    searchParams: { 'package-ids': JSON.stringify(['test/trigger:1.0.0@package']) },
  })
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(view.onUrlUpdate).not.toHaveBeenCalled()

  await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
  expect(
    await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' }),
  ).toBeInTheDocument()
  expect(view.onUrlUpdate).not.toHaveBeenCalled()
})

it('opens a marketplace URL when the missing role only decides on debugging', async () => {
  api.permission.mockResolvedValue({ install_permission: 'everyone', debug_permission: 'admins' })
  api.workspace.mockRejectedValue(new Error('Unavailable'))
  renderPage({
    props: { section: 'trigger' },
    rbacEnabled: false,
    currentWorkspace: null,
    searchParams: { 'package-ids': JSON.stringify(['test/trigger:1.0.0@package']) },
  })
  await waitFor(() => expect(api.workspace).toHaveBeenCalled())
  expect(
    await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' }),
  ).toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('opens the real local installer for a dropped tool package and clears it when cancelled', async () => {
  const user = userEvent.setup()
  renderPage({ props: { section: 'builtin' } })
  await screen.findByRole('button', { name: 'plugin.installAction' })
  const file = new File(['package'], 'tool.difypkg', { type: 'application/octet-stream' })
  fireEvent.drop(screen.getByRole('heading', { name: 'navigation.toolsPage.toolPlugin' }), {
    dataTransfer: { files: [file], types: ['Files'] },
  })
  const dialog = await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' })
  await waitFor(() => expect(api.upload).toHaveBeenCalledExactlyOnceWith(file, false))
  expect(within(dialog).getByText('tool.difypkg')).toBeInTheDocument()
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(
    screen.getByRole('heading', { name: 'navigation.toolsPage.toolPlugin' }),
  ).toBeInTheDocument()
})

it.each([
  {
    reason: 'permission',
    section: 'builtin' as const,
    workspacePermissionKeys: [],
    restrictLocalPackages: false,
    filename: 'tool.difypkg',
  },
  {
    reason: 'marketplace-only policy',
    section: 'builtin' as const,
    workspacePermissionKeys: permissions,
    restrictLocalPackages: true,
    filename: 'tool.difypkg',
  },
  {
    reason: 'workspace package entitlement',
    section: 'builtin' as const,
    workspacePermissionKeys: permissions,
    restrictLocalPackages: false,
    localPackageEnabled: false,
    filename: 'tool.difypkg',
  },
  {
    reason: 'non-tool category',
    section: 'trigger' as const,
    workspacePermissionKeys: permissions,
    restrictLocalPackages: false,
    filename: 'tool.difypkg',
  },
])(
  'ignores a package drop excluded by $reason',
  async ({
    section,
    workspacePermissionKeys,
    restrictLocalPackages,
    localPackageEnabled,
    filename,
  }) => {
    renderPage({
      props: { section },
      workspacePermissionKeys,
      restrictLocalPackages,
      localPackageEnabled,
    })
    await waitFor(() => expect(api.category).toHaveBeenCalled())
    fireEvent.drop(
      screen.getByRole('heading', {
        name:
          section === 'builtin'
            ? 'navigation.toolsPage.toolPlugin'
            : 'plugin.categorySingle.trigger',
      }),
      { dataTransfer: { files: [new File(['package'], filename)], types: ['Files'] } },
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(api.upload).not.toHaveBeenCalled()
  },
)

describe('rejected package drops', () => {
  const dropOnTools = (files: File[]) =>
    fireEvent.drop(screen.getByRole('heading', { name: 'navigation.toolsPage.toolPlugin' }), {
      dataTransfer: { files, types: ['Files'] },
    })

  beforeEach(() => {
    render(<AppToaster timeout={0} />)
  })
  afterEach(() => toast.dismiss())

  it('reports an unsupported file without installing it', async () => {
    renderPage({ props: { section: 'builtin' } })
    await screen.findByRole('button', { name: 'plugin.installAction' })

    dropOnTools([new File(['notes'], 'notes.txt')])

    expect(
      await screen.findByText('datasetCreation.stepOne.uploader.validation.typeError'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'plugin.installModal.installPlugin' })).toBeNull()
    expect(api.upload).not.toHaveBeenCalled()
  })

  it('reports a multi-package drop without installing either package', async () => {
    renderPage({ props: { section: 'builtin' } })
    await screen.findByRole('button', { name: 'plugin.installAction' })

    dropOnTools([
      new File(['package'], 'first.difypkg', { type: 'application/octet-stream' }),
      new File(['package'], 'second.difypkg', { type: 'application/octet-stream' }),
    ])

    expect(
      await screen.findByText('datasetCreation.stepOne.uploader.validation.count'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog', { name: 'plugin.installModal.installPlugin' })).toBeNull()
    expect(api.upload).not.toHaveBeenCalled()
  })
})
