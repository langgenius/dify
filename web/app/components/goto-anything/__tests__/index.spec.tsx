import type { MarketplacePlugin } from '@dify/contracts/marketplace'
import type { consoleClient } from '@/service/console'
import type { marketplaceClient } from '@/service/marketplace'
import { zAgentAppPartial } from '@dify/contracts/api/console/agent/zod.gen'
import { zAppPartial } from '@dify/contracts/api/console/apps/zod.gen'
import { zSkillResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { detectPlatform, useHotkey } from '@tanstack/react-hotkeys'
import {
  act,
  configure,
  fireEvent,
  getConfig,
  render as renderWithoutRouter,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { useReactFlow } from 'reactflow'
import { SystemModelDialog } from '@/app/components/header/account-setting/model-provider-page/system-model-selector/dialog'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowFlowHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { useWorkflowSearch } from '@/app/components/workflow/hooks/use-workflow-search'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { ThemeProvider } from '@/features/theme/provider'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { TEST_AGENT_ID, TEST_APP_ID, TEST_DATASET_ID } from '@/test/console/ids'
import { createModelCreditsFixture } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createPluginDeclarationFixture } from '@/test/fixtures/plugin'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { GotoAnything } from '../index'

const testNavigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, testNavigation)

const api = vi.hoisted(() => ({
  apps: vi.fn<typeof consoleClient.apps.get>(),
  datasets: vi.fn<typeof consoleClient.datasets.get>(),
  skills: vi.fn<typeof consoleClient.workspaces.current.skills.get>(),
  agents: vi.fn<typeof consoleClient.agent.get>(),
  marketplace: vi.fn<typeof marketplaceClient.searchAdvanced>(),
  install: vi.fn<typeof consoleClient.workspaces.current.plugin.install.marketplace.post>(),
  setLocale: vi.fn<(locale: string) => Promise<void>>(),
  agentEnabled: true,
}))
vi.mock('@langgenius/dify-ui/use-media-query', () => ({
  useMediaQuery: (query: string) => query === '(width >= 48rem)',
}))
vi.mock('@/i18n/client', () => ({ setLocaleOnClient: api.setLocale }))
vi.mock('@/features/agent-v2/feature-flag', () => ({
  isAgentV2Enabled: () => api.agentEnabled,
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.get': api.apps,
      'workspaces.current.defaultModel.get': async () => ({ data: null }),
      'workspaces.current.tools.builtin.get': async () => [],
      'workspaces.current.tools.api.get': async () => [],
      'workspaces.current.tools.workflow.get': async () => [],
      'workspaces.current.tools.mcp.get': async () => [],
      'datasets.get': api.datasets,
      'workspaces.current.skills.get': api.skills,
      'agent.get': api.agents,
      'workspaces.current.plugin.list.installations.ids.post': async () => ({ plugins: [] }),
      'workspaces.current.models.modelTypes.byModelType.get': async () => ({ data: [] }),
      'workspaces.current.modelProviders.credits.get': async () => createModelCreditsFixture(),
      'workspaces.current.plugin.tasks.get': async () => ({ tasks: [] }),
      'workspaces.current.plugin.marketplace.pkg.get': async () => ({
        manifest: createPluginDeclarationFixture(),
      }),
      'workspaces.current.plugin.install.marketplace.post': api.install,
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.plugin.permission.fetch.get': async () => ({
        install_permission: 'everyone',
        debug_permission: 'everyone',
      }),
    }),
  }
})
vi.mock('@/service/marketplace', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/marketplace')>()
  return {
    ...actual,
    marketplaceQuery: {
      ...actual.marketplaceQuery,
      searchAdvanced: {
        ...actual.marketplaceQuery.searchAdvanced,
        queryOptions: (
          options: Parameters<typeof actual.marketplaceQuery.searchAdvanced.queryOptions>[0],
        ) => {
          const original = actual.marketplaceQuery.searchAdvanced.queryOptions(options)
          const input = options.input
          return typeof input === 'symbol'
            ? original
            : { ...original, queryFn: () => api.marketplace(input) }
        },
      },
    },
  }
})

const page = <T,>(data: T[]) => ({ data, has_more: false, limit: 10, page: 1, total: data.length })
const app = (name = 'Research app') =>
  zAppPartial.parse(createAppDetailFixture({ name, permission_keys: ['app.acl.view_layout'] }))
const plugin: MarketplacePlugin = {
  type: 'plugin',
  org: 'dify',
  name: 'research-tool',
  plugin_id: 'dify/research-tool',
  version: '1.0.0',
  latest_version: '1.0.0',
  latest_package_identifier: 'dify/research-tool:1.0.0@hash',
  icon: '',
  verified: true,
  label: { en_US: 'Research plugin' },
  brief: { en_US: 'Research tools' },
  introduction: '',
  repository: '',
  category: 'tool',
  install_count: 1,
  endpoint: { settings: [] },
  tags: [],
  badges: [],
  verification: { authorized_category: 'community' },
  from: 'marketplace',
}
const darkTheme = /common.theme.dark/
const isMac = detectPlatform() === 'mac'
const triggerSearchShortcut = (target: HTMLElement = document.body) =>
  fireEvent.keyDown(target, { key: 'k', ctrlKey: !isMac, metaKey: isMac })

function setup({
  datasetOperator = false,
  enableAppDeploy = false,
  enableSkill = true,
  canInstall = true,
  canConfigureModels = true,
  deploymentEdition = 'ENTERPRISE' as 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD',
} = {}) {
  const { wrapper: ConsoleWrapper, queryClient } = createConsoleQueryWrapper({
    currentWorkspace: { role: datasetOperator ? 'dataset_operator' : 'owner' },
    features: { enable_skill: enableSkill },
    accountProfileMeta: { currentVersion: '1.0.0' },
    workspacePermissionKeys: [
      ...(canInstall ? ['plugin.install'] : []),
      ...(canConfigureModels ? ['plugin.model_config'] : []),
    ],
    systemFeatures: {
      deployment_edition: deploymentEdition,
      enable_app_deploy: enableAppDeploy,
      enable_marketplace: true,
      rbac_enabled: true,
      plugin_installation_permission: {
        plugin_installation_scope: 'all',
        restrict_to_marketplace_only: false,
      },
    },
  })
  render(
    <NuqsTestingAdapter>
      <ConsoleWrapper>
        <ThemeProvider defaultPreference="light">
          <GotoAnything />
          <SystemModelDialog />
          <AppToaster timeout={0} />
        </ThemeProvider>
      </ConsoleWrapper>
    </NuqsTestingAdapter>,
  )
  return { user: userEvent.setup(), queryClient }
}
const systemModelDialogName = 'modelProvider.modelProvider.systemModelSettingsTitle'
const findSystemModelDialog = () => screen.findByRole('dialog', { name: systemModelDialogName })
async function openSearch() {
  triggerSearchShortcut()
  const input = await screen.findByRole('combobox', { name: 'app.gotoAnything.searchTitle' })
  await waitFor(() => expect(input).toHaveFocus())
  return input
}
async function typeAndFlushSearch(input: HTMLElement, text: string, whileDebouncing?: () => void) {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const originalAsyncWrapper = getConfig().asyncWrapper
  // RTL's default asyncWrapper drains a timer it only advances through Jest globals;
  // wrap each keystroke directly in act() so scope-prefix commits flush before the next character.
  configure({
    asyncWrapper: async (callback) => {
      let result: unknown
      await act(async () => {
        result = await callback()
      })
      return result
    },
  })
  const user = userEvent.setup({ delay: null })
  try {
    await user.type(input, text)
    whileDebouncing?.()
    await act(() => vi.advanceTimersByTimeAsync(300))
    await act(() => vi.advanceTimersByTimeAsync(0))
  } finally {
    configure({ asyncWrapper: originalAsyncWrapper })
    vi.useRealTimers()
  }
}

beforeEach(() => {
  api.apps.mockReset().mockResolvedValue(page([]))
  api.datasets.mockReset().mockResolvedValue(page([]))
  api.skills.mockReset().mockResolvedValue(page([]))
  api.agents
    .mockReset()
    .mockResolvedValue({ ...page([]), publication_counts: { drafts: 0, published: 0 } })
  api.marketplace.mockReset().mockResolvedValue({ data: { plugins: [], total: 0 } })
  api.install.mockReset().mockResolvedValue({ all_installed: true, task_id: '' })
  testNavigation.router.push.mockReset()
  api.setLocale.mockReset().mockResolvedValue(undefined)
  api.agentEnabled = true
  testNavigation.navigate('/')
})
afterEach(() => {
  vi.restoreAllMocks()
  act(() => toast.dismiss())
})

it('switches language through the command palette without leaving the current route', async () => {
  const languageChange = createDeferred()
  api.setLocale.mockReturnValueOnce(languageChange.promise)
  const { user } = setup()
  await user.type(await openSearch(), '/language fr-FR')
  await user.click(await screen.findByRole('option', { name: /Français \(France\)/ }))
  expect(api.setLocale).toHaveBeenCalledExactlyOnceWith('fr-FR')
  await act(async () => languageChange.resolve())
  expect(testNavigation.router.push).not.toHaveBeenCalled()
})

it('reports a failed language command', async () => {
  api.setLocale.mockRejectedValueOnce(new Error('Language resources unavailable'))
  vi.spyOn(console, 'error').mockImplementation(() => {})
  const { user } = setup()
  await user.type(await openSearch(), '/language fr-FR')
  await user.click(await screen.findByRole('option', { name: /Français \(France\)/ }))
  await screen.findByText('common.api.actionFailed')
  expect(testNavigation.router.push).not.toHaveBeenCalled()
})

describe('search shortcut ownership', () => {
  it('suspends background commands while search is open and restores them after closing', async () => {
    const save = vi.fn()
    function BackgroundEditor() {
      useHotkey('Mod+S', save)
      return <button onClick={save}>Save document</button>
    }
    const { user } = setup()
    render(<BackgroundEditor />)
    const pressSave = (target: HTMLElement) =>
      fireEvent.keyDown(target, { key: 's', ctrlKey: !isMac, metaKey: isMac })

    pressSave(screen.getByRole('button', { name: 'Save document' }))
    expect(save).toHaveBeenCalledTimes(1)
    const input = await openSearch()
    pressSave(input)
    expect(save).toHaveBeenCalledTimes(1)
    expect(triggerSearchShortcut(input)).toBe(false)
    expect(
      fireEvent.keyDown(input, { key: 'k', ctrlKey: !isMac, metaKey: isMac, repeat: true }),
    ).toBe(false)
    expect(input).toHaveFocus()
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
      ).not.toBeInTheDocument(),
    )
    pressSave(screen.getByRole('button', { name: 'Save document' }))
    expect(save).toHaveBeenCalledTimes(2)
  })

  it('opens search, keeps the query on a repeated shortcut, and resets term and scope after closing', async () => {
    const { user } = setup()
    const input = await openSearch()
    await user.type(input, '@app research')
    const scopedInput = screen.getByRole('combobox', { name: 'app.gotoAnything.groups.apps' })
    triggerSearchShortcut()
    expect(scopedInput).toHaveValue('research')
    expect(scopedInput).toHaveFocus()
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
      ).not.toBeInTheDocument(),
    )
    expect(await openSearch()).toHaveValue('')
  })

  it('leaves shortcuts in unrelated editable controls to their owner', async () => {
    setup()
    render(<input aria-label="Other editor" />)
    const input = screen.getByRole('textbox', { name: 'Other editor' })
    triggerSearchShortcut(input)
    expect(
      screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
    ).not.toBeInTheDocument()
  })

  it('respects a shortcut already consumed by a local handler', () => {
    setup()
    render(<button onKeyDown={(event) => event.preventDefault()}>Local shortcut</button>)
    triggerSearchShortcut(screen.getByRole('button', { name: 'Local shortcut' }))
    expect(
      screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
    ).not.toBeInTheDocument()
  })

  it.each(['shiftKey', 'altKey'] as const)('does not claim Mod+K with %s', (modifier) => {
    setup()
    fireEvent.keyDown(document, { key: 'k', ctrlKey: !isMac, metaKey: isMac, [modifier]: true })
    expect(
      screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
    ).not.toBeInTheDocument()
  })

  it('does not claim K with the other platform modifier', () => {
    setup()
    fireEvent.keyDown(document, { key: 'k', ctrlKey: isMac, metaKey: !isMac })
    expect(
      screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
    ).not.toBeInTheDocument()
  })
})

describe('real commands', () => {
  it('lists commands, then scopes, without search syntax on the desktop home view', async () => {
    setup()
    await openSearch()

    const options = screen.getAllByRole('option')
    const theme = screen.getByRole('option', { name: /app.gotoAnything.actions.themeCategoryDesc/ })
    const apps = screen.getByRole('option', { name: 'app.gotoAnything.groups.apps' })
    expect(theme).not.toHaveTextContent('/theme')
    expect(apps).not.toHaveTextContent('@app')
    expect(options.indexOf(theme)).toBeLessThan(options.indexOf(apps))
  })

  it('opens a command page before executing a real theme choice', async () => {
    const { user } = setup()
    const input = await openSearch()
    await user.click(
      screen.getByRole('option', { name: /app.gotoAnything.actions.themeCategoryDesc/ }),
    )
    expect(input).toHaveValue('')
    await user.click(await screen.findByRole('option', { name: darkTheme }))
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
      ).not.toBeInTheDocument(),
    )
    expect(localStorage.getItem('theme')).toBe('dark')
  })

  it('executes a direct command once without a resource search', async () => {
    const { user } = setup()
    await user.type(await openSearch(), '/models')
    await screen.findByRole('option', { name: /modelProvider.modelProvider.systemModelSettings/ })
    await user.keyboard('{Enter}')
    expect(await findSystemModelDialog()).toBeInTheDocument()
    expect(testNavigation.router.push).not.toHaveBeenCalled()
    expect(api.apps).not.toHaveBeenCalled()
  })
  it('omits the models command without model configuration access', async () => {
    const { user } = setup({ canConfigureModels: false })
    await user.type(await openSearch(), '/')
    expect(
      await screen.findByRole('option', { name: /app.gotoAnything.actions.themeCategoryDesc/ }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('option', { name: /modelProvider.modelProvider.systemModelSettings/ }),
    ).not.toBeInTheDocument()
  })
  it('finds an action by name even when every remote provider fails', async () => {
    for (const request of [api.apps, api.datasets, api.skills, api.agents, api.marketplace])
      request.mockRejectedValue(new Error('Unavailable'))
    const { user } = setup()
    await typeAndFlushSearch(await openSearch(), 'models')
    await waitFor(() => expect(api.apps).toHaveBeenCalled())
    await user.click(
      await screen.findByRole('option', {
        name: /modelProvider.modelProvider.systemModelSettings/,
      }),
    )
    expect(await findSystemModelDialog()).toBeInTheDocument()
    expect(testNavigation.router.push).not.toHaveBeenCalled()
  })

  it('keeps the selected command stable when remote results arrive', async () => {
    const pending = createDeferred<Awaited<ReturnType<typeof api.apps>>>()
    api.apps.mockReturnValue(pending.promise)
    const { user } = setup()
    const input = await openSearch()
    await typeAndFlushSearch(input, 'models')
    const command = await screen.findByRole('option', {
      name: /modelProvider.modelProvider.systemModelSettings/,
    })
    await user.keyboard('{ArrowDown}')
    expect(input).toHaveAttribute('aria-activedescendant', command.id)
    await act(async () => pending.resolve(page([app('Models app')])))
    await screen.findByRole('option', { name: /Models app/ })
    expect(input).toHaveAttribute('aria-activedescendant', command.id)
    await user.keyboard('{Enter}')
    expect(await findSystemModelDialog()).toBeInTheDocument()
    expect(testNavigation.router.push).not.toHaveBeenCalled()
  })

  it('refreshes an open navigation submenu when workspace access changes', async () => {
    const { user, queryClient } = setup()
    await user.type(await openSearch(), '/go ')
    expect(await screen.findByRole('option', { name: /Skills/ })).toBeInTheDocument()
    act(() => seedCurrentWorkspaceQuery(queryClient, { role: 'dataset_operator' }))
    await waitFor(() =>
      expect(screen.queryByRole('option', { name: /Skills/ })).not.toBeInTheDocument(),
    )
    await user.click(screen.getByRole('option', { name: /Knowledge/ }))
    expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith('/datasets')
  })

  it('reports an external command failure and allows another attempt', async () => {
    const external = vi
      .spyOn(window, 'open')
      .mockImplementationOnce(() => {
        throw new Error('Window unavailable')
      })
      .mockReturnValue(null)
    const error = vi.spyOn(console, 'error').mockImplementation(() => {})
    const { user } = setup()
    await user.type(await openSearch(), '/docs')
    await user.keyboard('{Enter}')
    expect(await screen.findByText('common.api.actionFailed')).toBeInTheDocument()
    expect(error).toHaveBeenCalledWith('Goto Anything command failed:', expect.any(Error))
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'app.gotoAnything.searchTitle' }),
      ).not.toBeInTheDocument(),
    )
    await user.type(await openSearch(), '/docs')
    await user.keyboard('{Enter}')
    expect(external).toHaveBeenCalledTimes(2)
    expect(external).toHaveBeenLastCalledWith(
      expect.stringMatching(/^https:/),
      '_blank',
      'noopener,noreferrer',
    )
  })
})

describe('resource search', () => {
  it.each([
    ['app', `/app/${TEST_APP_ID}/configuration`],
    ['knowledge', `/datasets/${TEST_DATASET_ID}/documents`],
    ['skill', '/skills/skill-1'],
    ['agent', `/agents/${TEST_AGENT_ID}/configure`],
  ])('maps the %s response to its actual destination', async (kind, destination) => {
    api.apps.mockResolvedValue(page([app()]))
    api.datasets.mockResolvedValue(page([createDatasetFixture({ name: 'Research knowledge' })]))
    api.skills.mockResolvedValue(
      page([
        zSkillResponse.parse({
          id: 'skill-1',
          name: 'research',
          display_name: 'Research skill',
          description: '',
          icon: '',
          visibility: 'private',
          created_at: 1,
          updated_at: 1,
        }),
      ]),
    )
    api.agents.mockResolvedValue({
      ...page([zAgentAppPartial.parse(createAgentFixture({ name: 'Research agent' }))]),
      publication_counts: { drafts: 0, published: 1 },
    })
    const { user } = setup()
    await typeAndFlushSearch(await openSearch(), 'research')
    await user.click(await screen.findByRole('option', { name: new RegExp(`Research ${kind}`) }))
    expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(destination)
  })

  it('uses hit testing as the destination for external knowledge', async () => {
    api.datasets.mockResolvedValue(
      page([createDatasetFixture({ name: 'External knowledge', provider: 'external' })]),
    )
    const { user } = setup()
    await typeAndFlushSearch(await openSearch(), '@kb external')
    await user.click(await screen.findByRole('option', { name: /External knowledge/ }))
    expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(
      `/datasets/${TEST_DATASET_ID}/hitTesting`,
    )
  })

  it.each([
    ['ENTERPRISE' as const, `/app/${TEST_APP_ID}/access-config`],
    ['CLOUD' as const, `/app/${TEST_APP_ID}/access-point`],
  ])(
    'resolves app search destination on %s with resource access config gating',
    async (deploymentEdition, expectedDestination) => {
      api.apps.mockResolvedValue(
        page([
          zAppPartial.parse(
            createAppDetailFixture({
              name: 'Access App',
              permission_keys: ['app.acl.access_config', 'app.acl.access_point_view'],
            }),
          ),
        ]),
      )
      const { user } = setup({ deploymentEdition })
      await typeAndFlushSearch(await openSearch(), '@app access')
      await user.click(await screen.findByRole('option', { name: /Access App/ }))
      expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(expectedDestination)
    },
  )

  it.each([
    ['workflow', false, '/apps'],
    ['workflow', true, `/app/${TEST_APP_ID}/deploy`],
    ['advanced-chat', false, '/apps'],
    ['advanced-chat', true, `/app/${TEST_APP_ID}/deploy`],
  ] as const)(
    'resolves deploy-only %s search results with deployment enabled: %s',
    async (mode, enableAppDeploy, destination) => {
      api.apps.mockResolvedValue(page([{ ...app(), mode, permission_keys: ['app.acl.deploy'] }]))
      const { user } = setup({ enableAppDeploy })
      await typeAndFlushSearch(await openSearch(), '@app research')
      await user.click(await screen.findByRole('option', { name: /Research app/ }))
      expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(destination)
    },
  )

  it('shows only the apps themselves when the search is scoped to apps', async () => {
    api.apps.mockResolvedValue(page([{ ...app(), mode: 'workflow' }]))
    const { user } = setup()
    await typeAndFlushSearch(await openSearch(), '@app research')
    const appOption = await screen.findByRole('option', { name: /Research app/ })
    expect(screen.getAllByRole('option')).toEqual([appOption])
    await user.click(appOption)
    expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(
      `/app/${TEST_APP_ID}/workflow`,
    )
  })

  it('navigates the highlighted resource with the keyboard', async () => {
    api.apps.mockResolvedValue(page([app('Unique keyboard result')]))
    const { user } = setup()
    await typeAndFlushSearch(await openSearch(), 'unique')
    await screen.findByRole('option', { name: /Unique keyboard result/ })
    await user.keyboard('{ArrowDown}{Enter}')
    expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(
      `/app/${TEST_APP_ID}/configuration`,
    )
  })

  it.each([{ datasetOperator: true }, { enableSkill: false }])(
    'hides and excludes skills when workspace capabilities disallow them: %j',
    async (options) => {
      setup(options)
      const input = await openSearch()
      expect(
        screen.getByRole('option', { name: 'app.gotoAnything.groups.apps' }),
      ).toBeInTheDocument()
      expect(
        screen.queryByRole('option', { name: 'skill.skillManagement.title' }),
      ).not.toBeInTheDocument()
      await typeAndFlushSearch(input, 'research')
      await waitFor(() => expect(api.apps).toHaveBeenCalled())
      expect(api.skills).not.toHaveBeenCalled()
    },
  )

  it('hides and excludes agents when the feature is disabled', async () => {
    api.agentEnabled = false
    setup()
    const input = await openSearch()
    expect(screen.getByRole('option', { name: 'app.gotoAnything.groups.apps' })).toBeInTheDocument()
    expect(
      screen.getByRole('option', { name: 'app.gotoAnything.groups.plugins' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('option', { name: 'agentRoster.roster.title' }),
    ).not.toBeInTheDocument()
    await typeAndFlushSearch(input, 'research')
    await waitFor(() => expect(api.apps).toHaveBeenCalled())
    expect(api.agents).not.toHaveBeenCalled()
  })

  it('falls back to all resources when the selected scope becomes unavailable', async () => {
    const { user, queryClient } = setup()
    await user.type(await openSearch(), '@skill ')
    const scopedInput = screen.getByRole('combobox', { name: 'skill.skillManagement.title' })

    await act(() => seedCurrentWorkspaceQuery(queryClient, { role: 'dataset_operator' }))
    await user.type(scopedInput, 'r')

    const input = screen.getByRole('combobox', { name: 'app.gotoAnything.searchTitle' })
    expect(input).toBe(scopedInput)
    expect(input).toHaveValue('r')
    expect(input).toHaveFocus()
    await user.keyboard('{Backspace}{Backspace}')
    expect(input).toHaveValue('')
    expect(input).toHaveFocus()
  })

  it('leaves the scope behind when a command page opens', async () => {
    const { user } = setup()
    await user.type(await openSearch(), '@app /theme ')
    const pageInput = await screen.findByRole('combobox', {
      name: 'app.gotoAnything.actions.themeCategoryDesc',
    })
    await waitFor(() => expect(pageInput).toHaveFocus())

    await typeAndFlushSearch(pageInput, 'zzz')
    expect(await screen.findByText('app.gotoAnything.noResults')).toBeInTheDocument()

    await user.clear(pageInput)
    await user.keyboard('{Backspace}')
    expect(
      await screen.findByRole('combobox', { name: 'app.gotoAnything.searchTitle' }),
    ).toBeInTheDocument()
  })

  const searchProviders = ['apps', 'datasets', 'skills', 'agents', 'marketplace'] as const

  it.each([
    ['@app', 'apps', { page: 1, name: 'research' }],
    ['@kb', 'datasets', { page: 1, limit: 10, keyword: 'research' }],
    ['@skill', 'skills', { page: 1, limit: 10, keyword: 'research' }],
    ['@agents', 'agents', { page: 1, limit: 10, name: 'research', sort_by: 'last_modified' }],
  ] as const)(
    'searches only the selected %s provider with a trimmed term',
    async (scope, provider, query) => {
      setup()
      await typeAndFlushSearch(await openSearch(), `${scope} research `)
      await waitFor(() => expect(api[provider]).toHaveBeenCalledWith({ query }))
      for (const other of searchProviders.filter((name) => name !== provider))
        expect(api[other]).not.toHaveBeenCalled()
    },
  )

  it('turns a typed scope prefix into a token and sends only the term to that provider', async () => {
    setup()
    await typeAndFlushSearch(await openSearch(), '@app research')
    expect(screen.getByRole('combobox', { name: 'app.gotoAnything.groups.apps' })).toHaveValue(
      'research',
    )
    await waitFor(() =>
      expect(api.apps).toHaveBeenCalledWith({ query: { page: 1, name: 'research' } }),
    )
    expect(api.apps).toHaveBeenCalledTimes(1)
  })

  it('lists only scopes for a bare @', async () => {
    const { user } = setup()
    await user.type(await openSearch(), '@')

    expect(screen.getByRole('option', { name: 'app.gotoAnything.groups.apps' })).toBeInTheDocument()
    expect(
      screen.queryByRole('option', { name: /app.gotoAnything.actions.themeCategoryDesc/ }),
    ).not.toBeInTheDocument()
    expect(api.apps).not.toHaveBeenCalled()
  })
})

describe('workflow node integration', () => {
  it('keeps local results aligned with the search term and selects the real graph node', async () => {
    testNavigation.navigate(`/app/${TEST_APP_ID}/workflow`)
    const { result } = renderWorkflowFlowHook(
      () => {
        useWorkflowSearch()
        return useReactFlow()
      },
      { nodes: [createNode({ id: 'node-42', data: { title: 'Stable node' } })] },
    )
    const { user } = setup()
    const input = await openSearch()
    await typeAndFlushSearch(input, 'stable')
    await screen.findByRole('option', { name: /Stable node/ })
    await waitFor(() =>
      expect(api.apps).toHaveBeenCalledWith({ query: { page: 1, name: 'stable' } }),
    )
    await typeAndFlushSearch(input, 'unknown', () => {
      expect(screen.getByRole('option', { name: /Stable node/ })).toBeInTheDocument()
      expect(screen.getByRole('status')).toHaveTextContent('app.gotoAnything.searching')
    })
    await screen.findByText('app.gotoAnything.noResults')
    expect(screen.queryByRole('option', { name: /Stable node/ })).not.toBeInTheDocument()
    api.apps.mockClear()
    await user.clear(input)
    await typeAndFlushSearch(input, '@node stable')
    await user.click(await screen.findByRole('option', { name: /Stable node/ }))
    expect(result.current.getNode('node-42')?.data.selected).toBe(true)
    expect(api.apps).not.toHaveBeenCalled()
    expect(testNavigation.router.push).not.toHaveBeenCalled()
  })
})

describe('pending and failed searches', () => {
  it('preserves results until the next response replaces them, then announces an empty result', async () => {
    const pending = createDeferred<Awaited<ReturnType<typeof api.apps>>>()
    api.apps.mockResolvedValueOnce(page([app('Stable result')])).mockReturnValue(pending.promise)
    setup()
    const input = await openSearch()
    await typeAndFlushSearch(input, 'stable')
    await screen.findByRole('option', { name: /Stable result/ })
    await typeAndFlushSearch(input, ' next')
    await waitFor(() =>
      expect(api.apps).toHaveBeenCalledWith({ query: { page: 1, name: 'stable next' } }),
    )
    expect(screen.getByRole('option', { name: /Stable result/ })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('app.gotoAnything.searching')
    expect(input).toHaveAttribute('aria-controls', screen.getByRole('listbox').id)
    await act(async () => pending.resolve(page([])))
    expect(await screen.findByText('app.gotoAnything.noResults')).toBeInTheDocument()
    expect(screen.queryByText('Stable result')).not.toBeInTheDocument()
  })

  it('does not let a late remote response replace a command submenu', async () => {
    const pending = createDeferred<Awaited<ReturnType<typeof api.apps>>>()
    api.apps.mockReturnValue(pending.promise)
    const { user } = setup()
    const input = await openSearch()
    await typeAndFlushSearch(input, 'research')
    await waitFor(() => expect(api.apps).toHaveBeenCalled())
    await user.clear(input)
    await user.type(input, '/theme ')
    await screen.findByRole('option', { name: darkTheme })
    await act(async () => pending.resolve(page([app('Stale result')])))
    expect(screen.queryByText('Stale result')).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: darkTheme })).toBeInTheDocument()
  })

  it('keeps page choices visible while a new argument is being debounced', async () => {
    const { user } = setup()
    const input = await openSearch()
    await user.type(input, '/theme ')
    const pageInput = await screen.findByRole('combobox', {
      name: 'app.gotoAnything.actions.themeCategoryDesc',
    })
    await waitFor(() => expect(pageInput).toHaveFocus())
    expect(pageInput).toHaveValue('')
    await screen.findByRole('option', { name: darkTheme })
    await typeAndFlushSearch(pageInput, 'unknown', () => {
      expect(screen.getByRole('option', { name: darkTheme })).toBeInTheDocument()
      expect(screen.getByRole('status')).toHaveTextContent('app.gotoAnything.searching')
    })
    expect(await screen.findByText('app.gotoAnything.noResults')).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: darkTheme })).not.toBeInTheDocument()
  })

  it('announces a complete provider failure', async () => {
    for (const request of [api.apps, api.datasets, api.skills, api.agents, api.marketplace])
      request.mockRejectedValue(new Error('Unavailable'))
    setup()
    await typeAndFlushSearch(await openSearch(), 'zzzz')
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent('app.gotoAnything.searchFailed'),
    )
    expect(screen.queryByText('app.gotoAnything.someServicesUnavailable')).not.toBeInTheDocument()
  })

  it('keeps successful results available during a partial failure', async () => {
    api.apps.mockResolvedValue(page([app('Available result')]))
    api.marketplace.mockRejectedValue(new Error('Marketplace unavailable'))
    const { user } = setup()
    await typeAndFlushSearch(await openSearch(), 'available')
    await screen.findByRole('option', { name: /Available result/ })
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent(
        'app.gotoAnything.someServicesUnavailable',
      ),
    )
    const result = screen.getByRole('option', { name: /Available result/ })
    const notice = screen
      .getAllByText('app.gotoAnything.someServicesUnavailable')
      .find((element) => !screen.getByRole('status').contains(element))
    expect(notice?.compareDocumentPosition(result)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    await user.click(result)
    expect(testNavigation.router.push).toHaveBeenCalledExactlyOnceWith(
      `/app/${TEST_APP_ID}/configuration`,
    )
  })
})

describe('marketplace installation', () => {
  async function openPluginInstaller() {
    api.marketplace.mockResolvedValue({ data: { plugins: [plugin], total: 1 } })
    const { user } = setup()
    await typeAndFlushSearch(await openSearch(), '@plugin research')
    await user.click(await screen.findByRole('option', { name: /Research plugin/ }))
    const installer = await screen.findByRole('dialog', {
      name: 'plugin.installModal.installPlugin',
    })
    expect(within(installer).getByText('Research plugin')).toBeInTheDocument()
    expect(api.marketplace).toHaveBeenCalledWith({
      params: { kind: 'plugins' },
      body: { page: 1, page_size: 10, query: 'research' },
    })
    return { user, installer }
  }

  it('opens the real installer and closes it after cancel', async () => {
    const { user, installer } = await openPluginInstaller()
    await user.click(within(installer).getByRole('button', { name: 'common.operation.cancel' }))
    expect(api.install).not.toHaveBeenCalled()
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: /plugin.installModal/ })).not.toBeInTheDocument(),
    )
  })

  it('opens the real installer and closes it after install', async () => {
    const { user, installer } = await openPluginInstaller()
    const install = within(installer).getByRole('button', {
      name: 'plugin.installModal.install',
    })
    await waitFor(() => expect(install).toBeEnabled())
    await user.click(install)
    await screen.findByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
    expect(api.install).toHaveBeenCalledWith({
      body: { plugin_unique_identifiers: [plugin.latest_package_identifier] },
    })
    await user.click(
      within(
        screen.getByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' }),
      ).getByText('common.operation.close'),
    )
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: /plugin.installModal/ })).not.toBeInTheDocument(),
    )
  })

  it('does not search for plugins the member may not install', async () => {
    api.marketplace.mockResolvedValue({ data: { plugins: [plugin], total: 1 } })
    const { user } = setup({ canInstall: false })
    const input = await openSearch()
    await typeAndFlushSearch(input, 'research')
    await waitFor(() => expect(api.apps).toHaveBeenCalled())
    expect(api.marketplace).not.toHaveBeenCalled()
    await user.clear(input)
    await user.type(input, '@')
    expect(
      await screen.findByRole('option', { name: 'app.gotoAnything.groups.apps' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('option', { name: 'app.gotoAnything.groups.plugins' }),
    ).not.toBeInTheDocument()
  })
})
