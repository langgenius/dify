import type { Import } from '@dify/contracts/api/console/apps/types.gen'
import type { AppImportCallbacks } from '../use-app-import'
import type { consoleClient } from '@/service/console'
import {
  zGetAppsByAppIdResponse,
  zPostAppsImportsResponse,
} from '@dify/contracts/api/console/apps/zod.gen'
import { ORPCError } from '@orpc/client'
import { act, render as renderWithoutRouter, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DSLImportMode, DSLImportStatus } from '@/models/app'
import { consoleQuery } from '@/service/console'
import { httpErrorFromResponse } from '@/service/http-error'
import {
  renderHookWithConsoleQuery,
  renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter,
} from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import DSLConfirmModal from '../dsl-version-confirm-dialog'
import { useAppImport } from '../use-app-import'

const navigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, navigation)
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const mockImportDSL = vi.hoisted(() => vi.fn<typeof consoleClient.apps.imports.post>())
const mockImportDSLConfirm = vi.hoisted(() =>
  vi.fn<typeof consoleClient.apps.imports.byImportId.confirm.post>(),
)
const checkDependencies = vi.hoisted(() =>
  vi.fn<typeof consoleClient.apps.imports.byAppId.checkDependencies.get>(),
)
const getImportedApp = vi.hoisted(() => vi.fn<typeof consoleClient.apps.byAppId.get>())
const createImport = (overrides: Partial<Import> = {}) =>
  zPostAppsImportsResponse.parse({
    id: 'import-1',
    status: DSLImportStatus.PENDING,
    ...overrides,
  })
const consoleOptions = {
  workspacePermissionKeys: ['app.create_and_management'],
  systemFeatures: { rbac_enabled: true },
}
const hookOptions = { ...consoleOptions, wrapper: navigation.NavigationProvider }
const renderImport = () => renderHookWithConsoleQuery(useAppImport, hookOptions)
const renderImportWithConfirm = (callbacks: AppImportCallbacks) => {
  function ImportWithConfirm() {
    const appImport = useAppImport()
    return (
      <>
        <button
          type="button"
          onClick={() =>
            void appImport.startImport(
              { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'app: demo' },
              callbacks,
            )
          }
        >
          Import
        </button>
        <DSLConfirmModal {...appImport.versionConfirm} />
      </>
    )
  }
  return renderWithConsoleQuery(<ImportWithConfirm />, consoleOptions)
}
const renderScopedImport = (listMode: 'all' | 'agent') =>
  renderHookWithConsoleQuery(() => useAppImport({ listMode }), hookOptions)
const listModeMismatch = (listMode: 'all' | 'agent', appMode: 'agent' | 'workflow') => {
  const message = `An app of type '${appMode}' is not listed in mode '${listMode}'.`
  return new ORPCError('app_import_list_mode_mismatch', {
    defined: true,
    status: 400,
    message,
    data: {
      code: 'app_import_list_mode_mismatch',
      status: 400,
      message,
      details: { list_mode: listMode, app_mode: appMode },
    },
  })
}
const toastMocks = vi.hoisted(() => ({
  error: vi.fn(),
  success: vi.fn(),
  warning: vi.fn(),
}))

vi.mock('@/app/notifications', () => ({
  toast: toastMocks,
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.get': getImportedApp,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.imports.post': mockImportDSL,
      'apps.imports.byImportId.confirm.post': mockImportDSLConfirm,
      'apps.imports.byAppId.checkDependencies.get': checkDependencies,
    }),
  }
})

describe('useAppImport', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockImportDSL.mockReset()
    mockImportDSLConfirm.mockReset()
    checkDependencies.mockReset().mockResolvedValue({ leaked_dependencies: [] })
    getImportedApp
      .mockReset()
      .mockResolvedValue(
        zGetAppsByAppIdResponse.parse(
          createAppDetailFixture({ mode: 'agent', bound_agent_id: 'agent-1' }),
        ),
      )
  })

  it('sends the request body unchanged and opens the version confirmation when pending', async () => {
    mockImportDSL.mockResolvedValue(
      createImport({ imported_dsl_version: '0.2.0', current_dsl_version: '0.1.0' }),
    )
    const payload = {
      mode: DSLImportMode.YAML_CONTENT,
      yaml_content: 'app: demo',
      name: 'Imported app',
      icon_type: null,
      icon: null,
      icon_background: null,
      description: null,
    }
    const onPending = vi.fn()
    const user = userEvent.setup()

    function ImportPendingHarness() {
      const appImport = useAppImport()
      return (
        <>
          <button type="button" onClick={() => void appImport.startImport(payload, { onPending })}>
            Import
          </button>
          <DSLConfirmModal {...appImport.versionConfirm} />
        </>
      )
    }

    renderWithConsoleQuery(<ImportPendingHarness />, consoleOptions)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Import' }))

    expect(mockImportDSL).toHaveBeenCalledWith({ body: payload })
    expect(onPending).toHaveBeenCalledOnce()
    const confirmation = await screen.findByRole('alertdialog')
    expect(within(confirmation).getByText('0.2.0')).toBeInTheDocument()
    expect(within(confirmation).getByText('0.1.0')).toBeInTheDocument()
  })

  it('uploads an ifpkg file and sends any other file as DSL text', async () => {
    mockImportDSL.mockResolvedValue(createImport())
    const pkg = new File([new Uint8Array([0x50, 0x4b])], 'agent.IFPKG')
    const dsl = new File(['app: demo'], 'demo.yml', { type: 'text/yaml' })
    const { result } = renderImport()

    await act(async () => {
      await result.current.startImport(pkg)
    })
    await act(async () => {
      await result.current.startImport(dsl)
    })

    expect(mockImportDSL).toHaveBeenNthCalledWith(1, { body: { file: pkg } })
    expect(mockImportDSL).toHaveBeenNthCalledWith(2, {
      body: { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'app: demo' },
    })
    for (const [input] of mockImportDSL.mock.calls)
      expect(input.body).not.toHaveProperty('list_mode')
  })

  it.each(['all', 'agent'] as const)(
    'sends the %s list mode with every import source',
    async (listMode) => {
      mockImportDSL.mockResolvedValue(createImport())
      const pkg = new File([new Uint8Array([0x50, 0x4b])], 'agent.ifpkg')
      const dsl = new File(['app: demo'], 'demo.yml', { type: 'text/yaml' })
      const { result } = renderScopedImport(listMode)

      for (const source of [
        pkg,
        dsl,
        { mode: DSLImportMode.YAML_URL, yaml_url: 'https://a.test/app.yml' },
      ]) {
        await act(async () => {
          await result.current.startImport(source)
        })
      }

      expect(mockImportDSL.mock.calls.map(([input]) => input.body)).toEqual([
        { file: pkg, list_mode: listMode },
        { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'app: demo', list_mode: listMode },
        { mode: DSLImportMode.YAML_URL, yaml_url: 'https://a.test/app.yml', list_mode: listMode },
      ])
    },
  )

  it.each([
    { listMode: 'all', appMode: 'agent', message: 'app.newApp.importBelongsInAgents' },
    { listMode: 'agent', appMode: 'workflow', message: 'app.newApp.importBelongsInStudio' },
  ] as const)(
    'points an app the $listMode list does not show to the list it belongs in',
    async ({ listMode, appMode, message }) => {
      mockImportDSL.mockRejectedValue(listModeMismatch(listMode, appMode))
      const onAbandoned = vi.fn()
      const { result } = renderScopedImport(listMode)

      await act(async () => {
        await result.current.startImport(
          { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'app: demo' },
          { onAbandoned },
        )
      })

      expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith('app.newApp.appCreateFailed', {
        description: message,
      })
      expect(onAbandoned).toHaveBeenCalledOnce()
    },
  )

  it('refreshes the app list once an import completes', async () => {
    mockImportDSL.mockResolvedValue(
      createImport({ status: DSLImportStatus.COMPLETED, app_id: 'app-1', app_mode: 'workflow' }),
    )
    const { result, queryClient } = renderScopedImport('all')
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')

    await act(async () => {
      await result.current.startImport(
        { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'app: demo' },
        { redirect: false },
      )
    })

    expect(invalidateQueries).toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: consoleQuery.apps.get.key() }),
    )
  })

  it('shows response warnings and skips the redirect when asked', async () => {
    const completedResponse = createImport({
      id: 'import-1',
      status: DSLImportStatus.COMPLETED_WITH_WARNINGS,
      app_id: 'app-1',
      app_mode: 'workflow',
      permission_keys: [],
      warnings: [
        {
          code: 'agent_tool_authorization_required',
          path: 'agent_packages.agent_1.soul.tools.dify_tools.0',
          message: "Agent tool 'jina_search' requires authorization.",
          details: { tool_name: 'jina_search' },
        },
      ],
    })
    mockImportDSL.mockResolvedValue(completedResponse)
    const onCompleted = vi.fn()
    const { result } = renderImport()

    await act(async () => {
      await result.current.startImport(
        { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'app: demo' },
        { onCompleted, redirect: false },
      )
    })

    expect(onCompleted).toHaveBeenCalledExactlyOnceWith(completedResponse)
    expect(toastMocks.warning).toHaveBeenCalledWith('app.newApp.caution', {
      description: expect.anything(),
    })
    const warningDescription = toastMocks.warning.mock.calls[0]![1].description
    render(<>{warningDescription}</>)
    expect(screen.getByText("Agent tool 'jina_search' requires authorization.")).toBeInTheDocument()
    expect(screen.queryByText('app.newApp.appCreateDSLWarning')).not.toBeInTheDocument()
    expect(checkDependencies).toHaveBeenCalledWith({ params: { app_id: 'app-1' } })
    expect(navigation.router.push).not.toHaveBeenCalled()
  })

  it('completes a confirmed import with the callbacks given when it started', async () => {
    const pluginCheck =
      createDeferred<
        Awaited<ReturnType<typeof consoleClient.apps.imports.byAppId.checkDependencies.get>>
      >()
    const completedResponse = createImport({
      id: 'import-1',
      status: DSLImportStatus.COMPLETED_WITH_WARNINGS,
      app_id: 'app-1',
      app_mode: 'agent',
      permission_keys: ['app.acl.view_layout'],
      warnings: [
        {
          code: 'agent_file_omitted',
          path: 'agent.omitted_assets',
          message: 'Agent file was not included.',
          details: {},
        },
      ],
    })
    const onCompleted = vi.fn()
    const onAbandoned = vi.fn()
    mockImportDSL.mockResolvedValue(createImport({ app_mode: 'agent' }))
    mockImportDSLConfirm.mockResolvedValue(completedResponse)
    checkDependencies.mockReturnValue(pluginCheck.promise)
    const user = userEvent.setup()
    renderImportWithConfirm({ onCompleted, onAbandoned })

    await user.click(screen.getByRole('button', { name: 'Import' }))
    const confirmation = await screen.findByRole('alertdialog')
    await user.click(within(confirmation).getByRole('button', { name: 'app.newApp.Confirm' }))
    await waitFor(() => {
      expect(checkDependencies).toHaveBeenCalledWith({ params: { app_id: 'app-1' } })
    })
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(navigation.router.push).not.toHaveBeenCalled()

    await act(async () => {
      pluginCheck.resolve({ leaked_dependencies: [] })
    })
    await waitFor(() => expect(navigation.router.push).toHaveBeenCalledOnce())

    expect(mockImportDSLConfirm).toHaveBeenCalledExactlyOnceWith({
      params: { import_id: 'import-1' },
    })
    expect(onCompleted).toHaveBeenCalledExactlyOnceWith(completedResponse)
    expect(onAbandoned).not.toHaveBeenCalled()
    const warningDescription = toastMocks.warning.mock.calls[0]![1].description
    render(<>{warningDescription}</>)
    expect(screen.getByText('Agent file was not included.')).toBeInTheDocument()
    expect(getImportedApp).toHaveBeenCalledWith({ params: { app_id: 'app-1' } })
    expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith('/agents/agent-1/configure')
  })

  it('abandons the import when the version confirmation is cancelled', async () => {
    mockImportDSL.mockResolvedValue(createImport())
    const onAbandoned = vi.fn()
    const user = userEvent.setup()
    renderImportWithConfirm({ onAbandoned })

    await user.click(screen.getByRole('button', { name: 'Import' }))
    const confirmation = await screen.findByRole('alertdialog')
    await user.click(within(confirmation).getByRole('button', { name: 'app.newApp.Cancel' }))

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(onAbandoned).toHaveBeenCalledOnce()
    expect(mockImportDSLConfirm).not.toHaveBeenCalled()
  })

  it('reports a completed import without app metadata as a failure', async () => {
    mockImportDSL.mockResolvedValue(
      createImport({ status: DSLImportStatus.COMPLETED, app_id: 'app-1', app_mode: null }),
    )
    const onCompleted = vi.fn()
    const onAbandoned = vi.fn()
    const { result } = renderImport()

    await act(async () => {
      await result.current.startImport(
        { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'app: demo' },
        { onCompleted, onAbandoned },
      )
    })

    expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith('app.newApp.appCreateFailed', {
      description: undefined,
    })
    expect(onAbandoned).toHaveBeenCalledOnce()
    expect(onCompleted).not.toHaveBeenCalled()
    expect(checkDependencies).not.toHaveBeenCalled()
    expect(navigation.router.push).not.toHaveBeenCalled()
  })

  it('toasts the backend error when import status is failed', async () => {
    const importError =
      'Missing app data in YAML content. ' +
      "Not a valid Dify app DSL: the top-level 'app' section is required (found: meta)."
    mockImportDSL.mockResolvedValue(
      createImport({ id: 'import-failed', status: DSLImportStatus.FAILED, error: importError }),
    )
    const onAbandoned = vi.fn()
    const { result } = renderImport()

    await act(async () => {
      await result.current.startImport(
        { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'meta: {}\n' },
        { onAbandoned },
      )
    })

    expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith('app.newApp.appCreateFailed', {
      description: importError,
    })
    expect(onAbandoned).toHaveBeenCalledOnce()
  })

  it.each([
    {
      name: 'JSON',
      response: () => Response.json({ message: 'Missing app section' }, { status: 400 }),
      description: 'Missing app section',
    },
    { name: 'empty', response: () => new Response(null, { status: 500 }), description: 'HTTP 500' },
    {
      name: 'HTML',
      response: () => new Response('<html>Bad gateway</html>', { status: 502 }),
      description: 'HTTP 502',
    },
    { name: 'network', response: () => new Error('network'), description: 'network' },
  ])('shows one failure toast for a $name import error', async ({ response, description }) => {
    const error = response()
    mockImportDSL.mockRejectedValue(
      error instanceof Response ? await httpErrorFromResponse(error) : error,
    )
    const onAbandoned = vi.fn()
    const { result } = renderImport()

    await act(async () => {
      await result.current.startImport(
        { mode: DSLImportMode.YAML_CONTENT, yaml_content: 'meta: {}\n' },
        { onAbandoned },
      )
    })

    expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith('app.newApp.appCreateFailed', {
      description,
    })
    expect(onAbandoned).toHaveBeenCalledOnce()
  })

  it.each([
    { name: 'without a backend error', importError: undefined },
    { name: 'with a backend error', importError: 'Import confirmation expired' },
  ])(
    'keeps the version confirmation open when the confirmed import fails $name',
    async ({ importError }) => {
      mockImportDSL.mockResolvedValue(createImport())
      mockImportDSLConfirm.mockResolvedValue(
        createImport({ id: 'import-1', status: DSLImportStatus.FAILED, error: importError }),
      )
      const user = userEvent.setup()
      renderImportWithConfirm({})

      await user.click(screen.getByRole('button', { name: 'Import' }))
      const confirmation = await screen.findByRole('alertdialog')
      await user.click(within(confirmation).getByRole('button', { name: 'app.newApp.Confirm' }))

      await waitFor(() =>
        expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith('app.newApp.appCreateFailed', {
          description: importError,
        }),
      )
      expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    },
  )

  it('shows the backend error when confirmation rejects with an HTTP response', async () => {
    mockImportDSL.mockResolvedValue(createImport())
    mockImportDSLConfirm.mockRejectedValue(
      await httpErrorFromResponse(
        Response.json({ error: 'Import confirmation expired' }, { status: 400 }),
      ),
    )
    const user = userEvent.setup()
    renderImportWithConfirm({})

    await user.click(screen.getByRole('button', { name: 'Import' }))
    const confirmation = await screen.findByRole('alertdialog')
    await user.click(within(confirmation).getByRole('button', { name: 'app.newApp.Confirm' }))

    await waitFor(() =>
      expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith('app.newApp.appCreateFailed', {
        description: 'Import confirmation expired',
      }),
    )
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(within(confirmation).getByRole('button', { name: 'app.newApp.Confirm' })).toBeEnabled()
  })
})
