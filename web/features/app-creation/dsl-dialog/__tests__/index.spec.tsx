import type { ReactElement } from 'react'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { DSLImportMode, DSLImportStatus } from '@/models/app'
import { httpErrorFromResponse } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import CreateFromDSLDialog from '../index'

const mockPush = vi.fn()
const mockImportDSL = vi.fn()
const mockImportDSLConfirm = vi.fn()
const mockTrackCreateApp = vi.fn()
const mockHandleCheckPluginDependencies = vi.fn()
const mockGetRedirection = vi.fn()
const mockResolveImportedAppRedirectionTarget = vi.fn(
  async (target: Record<string, unknown>) => target,
)
const toastMocks = vi.hoisted(() => ({
  call: vi.fn(),
  success: vi.fn(),
  error: vi.fn(),
  warning: vi.fn(),
}))
let appCount = 0
let appLimit = 10
let mockWorkspacePermissionKeys: string[] = ['app.create_and_management']
const mockUserProfile = { id: 'user-1' }

vi.mock('@/utils/create-app-tracking', () => ({
  trackCreateApp: (...args: unknown[]) => mockTrackCreateApp(...args),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { createFeaturesFixture } = await import('@/test/console/features-fixture')
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.imports.post': ({ body }) => mockImportDSL(body),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'features.get': () => createFeaturesFixture({ apps: { size: appCount, limit: appLimit } }),
      'apps.imports.post': ({ body }) => mockImportDSL(body),
      'apps.imports.byImportId.confirm.post': ({ params }) => mockImportDSLConfirm(params),
    }),
  }
})
vi.mock('@/app/components/workflow/plugin-dependency/hooks', () => ({
  usePluginDependencies: () => ({
    handleCheckPluginDependencies: mockHandleCheckPluginDependencies,
  }),
}))

vi.mock('@/context/permission-state', async () => {
  const { createPermissionStateModuleMock } = await import('@/test/console/state-fixture')
  return createPermissionStateModuleMock(() => ({
    userProfile: mockUserProfile,
    workspacePermissionKeys: mockWorkspacePermissionKeys,
  }))
})

vi.mock('@/utils/app-redirection', () => ({
  getRedirection: (...args: unknown[]) => mockGetRedirection(...args),
}))

vi.mock('@/utils/imported-app-redirection', () => ({
  resolveImportedAppRedirectionTarget: (target: Record<string, unknown>) =>
    mockResolveImportedAppRedirectionTarget(target),
}))

vi.mock('@/app/notifications', () => ({
  toast: Object.assign((...args: unknown[]) => toastMocks.call(...args), {
    success: (...args: unknown[]) => toastMocks.success(...args),
    error: (...args: unknown[]) => toastMocks.error(...args),
    warning: (...args: unknown[]) => toastMocks.warning(...args),
  }),
}))

vi.mock('@/app/components/billing/apps-full-in-dialog', () => ({
  default: () => <div>apps-full</div>,
}))

function render(ui: ReactElement) {
  return renderWithConsoleQuery(ui, {
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: { apps: { size: appCount, limit: appLimit } },
  })
}

vi.mock('@/next/navigation', () => ({ useRouter: () => ({ push: mockPush }) }))

function submitWithKeyboard() {
  const target =
    screen.queryByRole('textbox') ??
    screen.queryByRole('button', { name: /operation\.create/i }) ??
    document.body
  fireEvent.keyDown(target, { key: 'Enter', ctrlKey: true })
  fireEvent.keyUp(target, { key: 'Enter', ctrlKey: true })
}

describe('CreateFromDSLDialog', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    mockResolveImportedAppRedirectionTarget.mockImplementation(async (target) => target)
    appCount = 0
    appLimit = 10
    mockWorkspacePermissionKeys = ['app.create_and_management']
  })

  const getCreateButton = () => screen.getByRole('button', { name: /operation\.create/i })
  const openURLTab = async (user: ReturnType<typeof userEvent.setup>, url?: string) => {
    await user.click(screen.getByRole('tab', { name: /importFromDSLUrl/ }))
    if (url) await user.type(screen.getByRole('textbox', { name: /importFromDSLUrl/ }), url)
  }

  it.each(['agent.ifpkg', 'agent.IFPKG'])(
    'imports %s as a binary file and handles Agent warnings',
    async (filename) => {
      const user = userEvent.setup()
      const file = new File([new Uint8Array([0x50, 0x4b, 0x00, 0xff])], filename)
      const readText = vi.spyOn(file, 'text')
      const onClose = vi.fn()
      mockImportDSL.mockResolvedValue({
        id: 'package-import',
        status: 'completed-with-warnings',
        app_id: 'agent-app',
        app_mode: 'agent',
        warnings: [
          { code: 'agent_skill_missing', path: 'skills.s_000001', message: 'Missing Skill' },
        ],
      })
      render(<CreateFromDSLDialog destination="roster" open onClose={onClose} droppedFile={file} />)
      await user.click(getCreateButton())

      await waitFor(() =>
        expect(mockImportDSL).toHaveBeenCalledWith({ file, destination: 'roster' }),
      )
      expect(readText).not.toHaveBeenCalled()
      expect(onClose).toHaveBeenCalledTimes(1)
      expect(toastMocks.warning).toHaveBeenCalledWith(expect.any(String), {
        description: expect.anything(),
      })
      expect(mockResolveImportedAppRedirectionTarget).toHaveBeenCalledWith({
        id: 'agent-app',
        mode: 'agent' as const,
        permission_keys: undefined,
      })
    },
  )

  it('accepts an ifpkg from the file picker even when the ordinary App quota is full', async () => {
    const user = userEvent.setup()
    appCount = 10
    appLimit = 10
    mockImportDSL.mockResolvedValue({
      id: 'import',
      status: 'completed',
      app_mode: 'agent',
    })
    render(<CreateFromDSLDialog destination="roster" open onClose={vi.fn()} />)
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')
    expect(input).not.toBeNull()
    if (!input) throw new Error('Missing file picker')
    const file = new File(['PK'], 'agent.ifpkg')
    await user.upload(input, file)

    expect(await screen.findByText('agent.ifpkg')).toBeInTheDocument()
    expect(screen.getByText('app.appPackage')).toBeInTheDocument()
    expect(screen.queryByText('apps-full')).not.toBeInTheDocument()
    await user.click(getCreateButton())
    await waitFor(() => expect(mockImportDSL).toHaveBeenCalledWith({ file, destination: 'roster' }))
  })

  it('should switch tabs and ignore shortcuts without valid input', async () => {
    const user = userEvent.setup()
    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)

    submitWithKeyboard()
    expect(mockImportDSL).not.toHaveBeenCalled()

    await user.click(screen.getByText(/(?:^|\.)importFromDSLUrl(?=$|:)/))
    expect(
      screen.getByPlaceholderText(/(?:^|\.)importAppUrlPlaceholder(?=$|:)/),
    ).toBeInTheDocument()
    submitWithKeyboard()
    expect(mockImportDSL).not.toHaveBeenCalled()
  })

  it('should initially focus Browse when the file import dialog opens', async () => {
    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /(?:^|\.)dslUploader\.browse(?=$|:)/ }),
      ).toHaveFocus()
    })
  })

  it('should move focus from each active tab directly to its first panel control', async () => {
    const user = userEvent.setup()
    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)

    const fileTab = screen.getByRole('tab', {
      name: /(?:^|\.)importFromFile(?=$|:)/,
    })
    const browseButton = screen.getByRole('button', {
      name: /(?:^|\.)dslUploader\.browse(?=$|:)/,
    })

    await user.click(fileTab)
    await user.tab()
    expect(browseButton).toHaveFocus()

    const urlTab = screen.getByRole('tab', {
      name: /(?:^|\.)importFromDSLUrl(?=$|:)/,
    })
    await user.click(urlTab)
    const urlInput = screen.getByRole('textbox', {
      name: /(?:^|\.)importFromDSLUrl(?=$|:)/,
    })

    await user.tab()
    expect(urlInput).toHaveFocus()
  })

  it('starts a fresh import session each time it opens', async () => {
    const user = userEvent.setup()
    const file = new File(['app: demo'], 'demo.yml', { type: 'text/yaml' })
    function Owner() {
      const [importState, setImportState] = useState<{ droppedFile?: File } | null>({
        droppedFile: file,
      })
      return (
        <>
          <button type="button" onClick={() => setImportState({})}>
            Open import
          </button>
          <CreateFromDSLDialog
            destination="studio"
            open={importState !== null}
            onClose={() => setImportState(null)}
            droppedFile={importState?.droppedFile}
          />
        </>
      )
    }
    render(<Owner />)
    expect(await screen.findByText('demo.yml')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /(?:^|\.)newApp\.Cancel(?=$|:)/ }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: 'Open import' }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.queryByText('demo.yml')).not.toBeInTheDocument()
  })

  it('should import from a URL and redirect after a successful import', async () => {
    const user = userEvent.setup()
    const handleClose = vi.fn()
    mockImportDSL.mockResolvedValue({
      id: 'import-1',
      status: DSLImportStatus.COMPLETED,
      app_id: 'app-1',
      app_mode: 'chat',
      permission_keys: ['app.acl.view_layout'],
    })

    render(<CreateFromDSLDialog destination="studio" open onClose={handleClose} />)
    await openURLTab(user)

    await user.type(
      screen.getByRole('textbox', { name: /importFromDSLUrl/ }),
      'https://example.com/app.yml',
    )

    await user.click(getCreateButton())

    expect(mockImportDSL).toHaveBeenCalledWith({
      mode: DSLImportMode.YAML_URL,
      destination: 'studio',
      yaml_url: 'https://example.com/app.yml',
    })
    expect(mockTrackCreateApp).toHaveBeenCalledWith({
      source: 'studio_upload',
      appMode: 'chat' as const,
    })
    expect(handleClose).toHaveBeenCalledTimes(1)
    expect(mockHandleCheckPluginDependencies).toHaveBeenCalledWith('app-1')
    expect(mockGetRedirection).toHaveBeenCalledWith(
      { id: 'app-1', mode: 'chat', permission_keys: ['app.acl.view_layout'] },
      mockPush,
      {
        currentUserId: 'user-1',
        resourceMaintainer: 'user-1',
        workspacePermissionKeys: ['app.create_and_management'],
        isRbacEnabled: false,
      },
    )
  })

  it('should pass creator context when import response has no permission keys', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({
      id: 'import-no-permissions',
      status: DSLImportStatus.COMPLETED,
      app_id: 'app-no-permissions',
      app_mode: 'workflow',
    })

    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/app.yml')

    await user.click(getCreateButton())

    expect(mockGetRedirection).toHaveBeenCalledWith(
      { id: 'app-no-permissions', mode: 'workflow' as const, permission_keys: undefined },
      mockPush,
      {
        currentUserId: 'user-1',
        resourceMaintainer: 'user-1',
        workspacePermissionKeys: ['app.create_and_management'],
        isRbacEnabled: false,
      },
    )
  })

  it('should import from a file with the loaded file content', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({
      id: 'import-2',
      status: DSLImportStatus.COMPLETED_WITH_WARNINGS,
      app_id: 'app-2',
      app_mode: 'agent',
      permission_keys: ['app.acl.view_layout'],
      warnings: [
        {
          code: 'agent_secret_required',
          path: 'agent_packages.agent_1.soul.env.secret_refs',
          message: "Agent secret 'SEARCH_TOKEN' must be configured.",
          details: { name: 'SEARCH_TOKEN' },
        },
      ],
    })

    render(
      <CreateFromDSLDialog
        destination="studio"
        open
        onClose={vi.fn()}
        droppedFile={new File(['app: demo'], 'demo.yml', { type: 'text/yaml' })}
      />,
    )

    await waitFor(() => {
      expect(screen.getByText(/(?:^|\.)demo\.yml(?=$|:)/)).toBeInTheDocument()
    })

    await user.click(getCreateButton())

    expect(mockImportDSL).toHaveBeenCalledWith({
      mode: DSLImportMode.YAML_CONTENT,
      destination: 'studio',
      yaml_content: 'app: demo',
    })
    expect(toastMocks.warning).toHaveBeenCalledWith(
      expect.stringMatching(/(?:^|\.)newApp\.caution(?=$|:)/),
      { description: expect.anything() },
    )
  })

  it('should lock the complete file import while reading its content', async () => {
    const user = userEvent.setup()
    let resolveFileText!: (value: string) => void
    const file = new File(['app: demo'], 'demo.yml', { type: 'text/yaml' })
    const readFile = vi.spyOn(file, 'text').mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveFileText = resolve
        }),
    )
    const handleClose = vi.fn()
    mockImportDSL.mockResolvedValue({
      id: 'import-file-in-flight',
      status: DSLImportStatus.COMPLETED,
      app_id: 'app-1',
      app_mode: 'chat',
      permission_keys: ['app.acl.view_layout'],
    })

    render(
      <CreateFromDSLDialog destination="studio" open onClose={handleClose} droppedFile={file} />,
    )

    await user.click(getCreateButton())
    await waitFor(() => expect(readFile).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(getCreateButton()).toHaveAttribute('aria-disabled', 'true'))

    await user.click(getCreateButton())
    await user.click(screen.getAllByRole('button', { name: /(?:^|\.)newApp\.Cancel(?=$|:)/ })[0]!)
    await user.keyboard('{Escape}')

    expect(readFile).toHaveBeenCalledTimes(1)
    expect(mockImportDSL).not.toHaveBeenCalled()
    expect(handleClose).not.toHaveBeenCalled()

    resolveFileText('app: demo')

    await waitFor(() =>
      expect(mockImportDSL).toHaveBeenCalledExactlyOnceWith({
        mode: DSLImportMode.YAML_CONTENT,
        destination: 'studio',
        yaml_content: 'app: demo',
      }),
    )
  })

  it('should remove the current file and keep the create shortcut guarded', async () => {
    const user = userEvent.setup()
    render(
      <CreateFromDSLDialog
        destination="studio"
        open
        onClose={vi.fn()}
        droppedFile={new File(['app: demo'], 'demo.yml', { type: 'text/yaml' })}
      />,
    )

    await waitFor(() => {
      expect(screen.getByText(/(?:^|\.)demo\.yml(?=$|:)/)).toBeInTheDocument()
    })

    const removeButton = screen.getByRole('button', { name: 'common.operation.delete' })
    await user.click(removeButton)

    await waitFor(() => expect(getCreateButton()).toBeDisabled())
    expect(screen.queryByText(/(?:^|\.)demo\.yml(?=$|:)/)).not.toBeInTheDocument()

    submitWithKeyboard()
    expect(mockImportDSL).not.toHaveBeenCalled()
  })

  it('should show the DSL mismatch modal and confirm a pending import', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({
      id: 'import-3',
      status: DSLImportStatus.PENDING,
      imported_dsl_version: '1.0.0',
      current_dsl_version: '2.0.0',
    })
    mockImportDSLConfirm.mockResolvedValue({
      status: DSLImportStatus.COMPLETED,
      app_id: 'app-3',
      app_mode: 'workflow',
      permission_keys: ['app.acl.view_layout'],
    })

    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/app.yml')

    await user.click(getCreateButton())

    expect(
      screen.getAllByText(/(?:^|\.)newApp\.appCreateDSLErrorTitle(?=$|:)/)[0],
    ).toBeInTheDocument()

    await user.click(screen.getAllByRole('button', { name: /(?:^|\.)newApp\.Confirm(?=$|:)/ })[0]!)

    expect(mockImportDSLConfirm).toHaveBeenCalledWith({
      import_id: 'import-3',
    })
    expect(mockTrackCreateApp).toHaveBeenCalledWith({
      source: 'studio_upload',
      appMode: 'workflow' as const,
    })
    expect(mockGetRedirection).toHaveBeenCalledWith(
      { id: 'app-3', mode: 'workflow' as const, permission_keys: ['app.acl.view_layout'] },
      mockPush,
      {
        currentUserId: 'user-1',
        resourceMaintainer: 'user-1',
        workspacePermissionKeys: ['app.create_and_management'],
        isRbacEnabled: false,
      },
    )
  })

  it.each([false, true])(
    'navigates after a dependency check fails for an import (confirmed: %s)',
    async (confirmed) => {
      const user = userEvent.setup()
      const completed = {
        status: DSLImportStatus.COMPLETED,
        app_id: 'created-app',
        app_mode: 'workflow',
      }
      mockImportDSL.mockResolvedValue(
        confirmed ? { id: 'pending-import', status: DSLImportStatus.PENDING } : completed,
      )
      mockImportDSLConfirm.mockResolvedValue(completed)
      // The dependency owner has already reported its request failure.
      mockHandleCheckPluginDependencies.mockResolvedValue(false)
      const onClose = vi.fn()
      render(<CreateFromDSLDialog destination="studio" open onClose={onClose} />)
      await openURLTab(user, 'https://example.com/app.yml')
      await user.click(getCreateButton())
      if (confirmed)
        await user.click(await screen.findByRole('button', { name: /newApp\.Confirm/ }))

      await waitFor(() => expect(mockGetRedirection).toHaveBeenCalled())
      expect(onClose).toHaveBeenCalledTimes(1)
      expect(toastMocks.error).not.toHaveBeenCalled()
    },
  )

  it('should surface Agent warnings after confirming a pending import', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({
      id: 'agent-import-pending',
      status: DSLImportStatus.PENDING,
      imported_dsl_version: '1.0.0',
      current_dsl_version: '2.0.0',
    })
    mockImportDSLConfirm.mockResolvedValue({
      status: DSLImportStatus.COMPLETED_WITH_WARNINGS,
      app_id: 'agent-app-1',
      app_mode: 'agent',
      warnings: [
        {
          code: 'agent_tool_authorization_required',
          path: 'agent_packages.agent_1.soul.tools.dify_tools.0',
          message: "Agent tool 'web_search' requires authorization.",
          details: { tool_name: 'web_search' },
        },
      ],
    })
    mockResolveImportedAppRedirectionTarget.mockResolvedValueOnce({
      id: 'agent-app-1',
      mode: 'agent' as const,
      permission_keys: undefined,
      bound_agent_id: 'agent-1',
    })

    render(<CreateFromDSLDialog destination="roster" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/agent.yml')

    await user.click(getCreateButton())
    await user.click(screen.getAllByRole('button', { name: /newApp\.Confirm/ })[0]!)

    expect(toastMocks.warning).toHaveBeenCalledWith(expect.stringMatching(/newApp\.caution/), {
      description: expect.anything(),
    })
    expect(mockResolveImportedAppRedirectionTarget).toHaveBeenCalledWith({
      id: 'agent-app-1',
      mode: 'agent' as const,
      permission_keys: undefined,
    })
    expect(mockGetRedirection).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'agent-app-1',
        mode: 'agent' as const,
        bound_agent_id: 'agent-1',
      }),
      mockPush,
      expect.any(Object),
    )
  })

  it('should close the DSL mismatch modal when dialog requests close', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({
      id: 'import-close',
      status: DSLImportStatus.PENDING,
      imported_dsl_version: '1.0.0',
      current_dsl_version: '2.0.0',
    })

    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/app.yml')

    await user.click(getCreateButton())

    expect(screen.getByText(/(?:^|\.)newApp\.appCreateDSLErrorTitle(?=$|:)/)).toBeInTheDocument()

    await user.keyboard('{Escape}')

    await waitFor(() => {
      expect(
        screen.queryByText(/(?:^|\.)newApp\.appCreateDSLErrorTitle(?=$|:)/),
      ).not.toBeInTheDocument()
    })
  })

  it('should show import progress and lock dialog interactions while a request is in flight', async () => {
    const user = userEvent.setup()
    let resolveImport!: (value: {
      id: string
      status: DSLImportStatus
      app_id: string
      app_mode: string
      permission_keys?: string[]
    }) => void
    mockImportDSL.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveImport = resolve
        }),
    )
    const handleClose = vi.fn()

    render(<CreateFromDSLDialog destination="studio" open onClose={handleClose} />)
    await openURLTab(user, 'https://example.com/app.yml')

    await user.click(getCreateButton())
    await waitFor(() => expect(mockImportDSL).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(getCreateButton()).toHaveAttribute('aria-disabled', 'true'))
    await user.click(getCreateButton())
    expect(mockImportDSL).toHaveBeenCalledTimes(1)
    expect(screen.getByText(/(?:^|\.)importFromFile(?=$|:)/).closest('button')).toHaveAttribute(
      'aria-disabled',
      'true',
    )

    await user.click(screen.getAllByRole('button', { name: /(?:^|\.)newApp\.Cancel(?=$|:)/ })[0]!)
    await user.keyboard('{Escape}')
    expect(handleClose).not.toHaveBeenCalled()

    await act(async () => {
      resolveImport({
        id: 'import-in-flight',
        status: DSLImportStatus.COMPLETED,
        app_id: 'app-1',
        app_mode: 'chat',
        permission_keys: ['app.acl.view_layout'],
      })
    })
  })

  it('should show confirmation progress and prevent cancellation while confirming', async () => {
    const user = userEvent.setup()
    let resolveConfirm!: (value: {
      id: string
      status: DSLImportStatus
      app_id: string
      app_mode: string
    }) => void
    mockImportDSL.mockResolvedValue({
      id: 'import-confirming',
      status: DSLImportStatus.PENDING,
      imported_dsl_version: '1.0.0',
      current_dsl_version: '2.0.0',
    })
    mockImportDSLConfirm.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveConfirm = resolve
        }),
    )

    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/app.yml')

    await user.click(getCreateButton())

    const confirmButton = screen.getByRole('button', {
      name: /(?:^|\.)newApp\.Confirm(?=$|:)/,
    })
    await user.click(confirmButton)

    await waitFor(() => expect(mockImportDSLConfirm).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(confirmButton).toHaveAttribute('aria-disabled', 'true'))
    await user.click(confirmButton)
    expect(mockImportDSLConfirm).toHaveBeenCalledTimes(1)

    const cancelButton = screen
      .getAllByRole('button', { name: /(?:^|\.)newApp\.Cancel(?=$|:)/ })
      .at(-1)!
    expect(cancelButton).toBeDisabled()
    await user.click(cancelButton)
    expect(screen.getByText(/(?:^|\.)newApp\.appCreateDSLErrorTitle(?=$|:)/)).toBeInTheDocument()

    await act(async () => {
      resolveConfirm({
        id: 'import-confirming',
        status: DSLImportStatus.COMPLETED,
        app_id: 'app-confirming',
        app_mode: 'workflow',
      })
    })
  })

  it('validates and submits the URL with Enter inside the dialog form', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({ id: 'import-enter', status: DSLImportStatus.FAILED })
    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user)
    const input = screen.getByRole('textbox', { name: /importFromDSLUrl/ })
    await user.click(input)
    await user.keyboard('{Enter}')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(mockImportDSL).not.toHaveBeenCalled()
    await user.type(input, 'https://example.com/app.yml{Enter}')
    await waitFor(() =>
      expect(mockImportDSL).toHaveBeenCalledExactlyOnceWith({
        mode: DSLImportMode.YAML_URL,
        destination: 'studio',
        yaml_url: 'https://example.com/app.yml',
      }),
    )
  })

  it('submits a URL through the keyboard shortcut', async () => {
    const user = userEvent.setup()
    const handleClose = vi.fn()
    mockImportDSL.mockResolvedValue({
      id: 'import-shortcut',
      status: DSLImportStatus.COMPLETED,
      app_id: 'app-shortcut',
      app_mode: 'chat',
      permission_keys: ['app.acl.view_layout'],
    })

    render(<CreateFromDSLDialog destination="studio" open onClose={handleClose} />)
    await openURLTab(user, 'https://example.com/app.yml')

    fireEvent.keyDown(document.body, { key: 'Enter', ctrlKey: true })
    fireEvent.keyUp(document.body, { key: 'Enter', ctrlKey: true })
    const input = screen.getByRole('textbox')
    fireEvent.keyDown(input, { key: 'Enter', ctrlKey: true, isComposing: true })
    fireEvent.keyUp(input, { key: 'Enter', ctrlKey: true })
    expect(mockImportDSL).not.toHaveBeenCalled()
    submitWithKeyboard()

    await waitFor(() => {
      expect(mockImportDSL).toHaveBeenCalledWith({
        mode: DSLImportMode.YAML_URL,
        destination: 'studio',
        yaml_url: 'https://example.com/app.yml',
      })
    })
  })

  it('submits through the keyboard shortcut while focus rests on the dialog itself', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({ id: 'import-popup-focus', status: DSLImportStatus.FAILED })
    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/app.yml')
    const dialog = screen.getByRole('dialog')
    dialog.focus()
    expect(dialog).toHaveFocus()

    fireEvent.keyDown(dialog, { key: 'Enter', ctrlKey: true })

    await waitFor(() =>
      expect(mockImportDSL).toHaveBeenCalledExactlyOnceWith({
        mode: DSLImportMode.YAML_URL,
        destination: 'studio',
        yaml_url: 'https://example.com/app.yml',
      }),
    )
  })

  it.each(['https://example.com/agent.ifpkg', 'https://example.com/download'])(
    'lets the server classify URL imports when the ordinary App quota is full: %s',
    async (url) => {
      const user = userEvent.setup()
      appCount = 10
      mockImportDSL.mockResolvedValue({
        id: 'package-import',
        status: 'completed',
        app_mode: 'agent',
      })
      render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
      expect(screen.getByText('apps-full')).toBeInTheDocument()
      await user.click(screen.getByRole('tab', { name: 'app.importFromDSLUrl' }))
      expect(screen.queryByText('apps-full')).not.toBeInTheDocument()
      await user.type(screen.getByRole('textbox', { name: 'app.importFromDSLUrl' }), url)
      await user.click(getCreateButton())
      await waitFor(() =>
        expect(mockImportDSL).toHaveBeenCalledWith({
          mode: 'yaml-url',
          yaml_url: url,
          destination: 'studio',
        }),
      )
    },
  )

  it('keeps the ordinary App quota guard for local DSL files', async () => {
    const user = userEvent.setup()
    appCount = 10
    render(
      <CreateFromDSLDialog
        destination="studio"
        open
        onClose={vi.fn()}
        droppedFile={new File(['app: demo'], 'demo.yaml')}
      />,
    )
    expect(screen.getByText('apps-full')).toBeInTheDocument()
    expect(getCreateButton()).toBeDisabled()
    await user.click(getCreateButton())
    submitWithKeyboard()
    expect(mockImportDSL).not.toHaveBeenCalled()
  })

  it('shows supported formats, rejects unsupported files, and allows a package dropped into the dialog', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({
      id: 'package-import',
      status: 'completed',
      app_mode: 'agent',
    })
    render(<CreateFromDSLDialog destination="roster" open onClose={vi.fn()} />)
    expect(
      screen.getByRole('button', { name: 'app.dslUploader.browse' }),
    ).toHaveAccessibleDescription('app.importAppFormats')
    const panel = screen.getByRole('tabpanel', { name: 'app.importFromFile' })
    const dropTarget = screen.getByText('app.importAppFormats')
    fireEvent.drop(dropTarget, {
      dataTransfer: { types: ['Files'], files: [new File(['no'], 'invalid.zip')] },
    })
    expect(getCreateButton()).toBeDisabled()
    expect(panel).not.toHaveTextContent('invalid.zip')
    expect(toastMocks.error).toHaveBeenCalledWith(
      expect.stringContaining('dslUploader.invalidFileType'),
    )
    const file = new File(['PK'], 'Agent.IFPKG')
    fireEvent.drop(dropTarget, { dataTransfer: { types: ['Files'], files: [file] } })
    expect(screen.getByRole('group', { name: 'Agent.IFPKG' })).toHaveAccessibleDescription(
      expect.stringContaining('app.appPackage'),
    )
    await user.click(getCreateButton())
    await waitFor(() => expect(mockImportDSL).toHaveBeenCalledWith({ file, destination: 'roster' }))
  })

  it('should show failure toasts for failed and rejected imports', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValueOnce({
      id: 'import-failed',
      status: DSLImportStatus.FAILED,
      error: 'Invalid YAML format',
    })
    mockImportDSL.mockRejectedValueOnce(
      await httpErrorFromResponse(
        Response.json({ message: 'Package checksum mismatch' }, { status: 400 }),
      ),
    )

    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/app.yml')

    await user.click(getCreateButton())
    expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith(
      expect.stringMatching(/newApp\.appCreateFailed/),
      { description: 'Invalid YAML format' },
    )

    await user.click(getCreateButton())
    expect(toastMocks.error).toHaveBeenCalledTimes(2)
    expect(toastMocks.error).toHaveBeenLastCalledWith(
      expect.stringMatching(/(?:^|\.)newApp\.appCreateFailed(?=$|:)/),
      { description: 'Package checksum mismatch' },
    )
  })

  it.each([
    [
      'JSON',
      () => Response.json({ error: 'Import confirmation expired' }, { status: 400 }),
      'Import confirmation expired',
    ],
    ['empty', () => new Response(null, { status: 500 }), 'HTTP 500'],
  ] as const)(
    'reports a %s HTTP failure when confirming an import',
    async (_, response, description) => {
      const user = userEvent.setup()
      mockImportDSL.mockResolvedValue({
        id: 'pending-import',
        status: DSLImportStatus.PENDING,
        imported_dsl_version: '1.0.0',
        current_dsl_version: '2.0.0',
      })
      mockImportDSLConfirm.mockRejectedValueOnce(await httpErrorFromResponse(response()))
      const onClose = vi.fn()
      render(<CreateFromDSLDialog destination="studio" open onClose={onClose} />)
      await openURLTab(user, 'https://example.com/app.yml')

      await user.click(getCreateButton())
      await user.click(await screen.findByRole('button', { name: /newApp\.Confirm/ }))

      await waitFor(() => {
        expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith(
          expect.stringMatching(/newApp\.appCreateFailed/),
          { description },
        )
      })
      expect(onClose).not.toHaveBeenCalled()
    },
  )

  it('should handle pending import confirmation failures and cancellation', async () => {
    const user = userEvent.setup()
    mockImportDSL.mockResolvedValue({
      id: 'import-4',
      status: DSLImportStatus.PENDING,
      imported_dsl_version: '1.0.0',
      current_dsl_version: '2.0.0',
    })
    mockImportDSLConfirm
      .mockResolvedValueOnce({
        status: DSLImportStatus.FAILED,
        error: 'Confirm failed',
      })
      .mockRejectedValueOnce(new Error('boom'))

    render(<CreateFromDSLDialog destination="studio" open onClose={vi.fn()} />)
    await openURLTab(user, 'https://example.com/app.yml')

    await user.click(getCreateButton())

    await user.click(
      screen.getAllByRole('button', { name: /(?:^|\.)newApp\.Cancel(?=$|:)/ }).at(-1)!,
    )
    expect(
      screen.queryByText(/(?:^|\.)newApp\.appCreateDSLErrorTitle(?=$|:)/),
    ).not.toBeInTheDocument()

    await user.click(getCreateButton())
    await user.click(screen.getAllByRole('button', { name: /(?:^|\.)newApp\.Confirm(?=$|:)/ })[0]!)
    expect(toastMocks.error).toHaveBeenCalledExactlyOnceWith(
      expect.stringMatching(/newApp\.appCreateFailed/),
      { description: 'Confirm failed' },
    )

    await user.click(screen.getAllByRole('button', { name: /(?:^|\.)newApp\.Confirm(?=$|:)/ })[0]!)
    expect(toastMocks.error).toHaveBeenCalledTimes(2)
    expect(toastMocks.error).toHaveBeenLastCalledWith(
      expect.stringMatching(/(?:^|\.)newApp\.appCreateFailed(?=$|:)/),
      { description: 'boom' },
    )
  })
})
