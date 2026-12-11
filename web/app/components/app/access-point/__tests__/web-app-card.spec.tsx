import type {
  AppDetailWithSite,
  AppMode,
  AppSiteResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { PublishedWorkflow } from '../shared/utils'
import type { InputVar, Node } from '@/app/components/workflow/types'
import { QueryClientProvider, useSuspenseQuery } from '@tanstack/react-query'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { BlockEnum, InputVarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { AccessMode } from '@/models/access-control'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedSystemFeatures } from '@/test/console/query-data'
import { render } from '@/test/console/render'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { createTestQueryClient } from '@/test/query-client'
import { basePath } from '@/utils/var'
import { WebAppAccessPointCard } from '../built-in-access-points/web-app-card'

const mocks = vi.hoisted(() => ({
  appInfo: null as AppDetailWithSite | null,
  getAppDetail: vi.fn<() => Promise<AppDetailWithSite | null>>(),
  isUserAllowedToAccessWebApp: vi.fn<() => Promise<{ result: boolean }>>(),
  siteEnable: vi.fn(),
  accessSubjects: vi.fn(),
  updateAccess: vi.fn(),
  resetSiteAccessToken: vi.fn().mockResolvedValue({}),
}))

vi.mock('@/app/notifications', () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
  },
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.get': mocks.getAppDetail,
      'apps.byAppId.siteEnable.post': mocks.siteEnable,
      'apps.byAppId.site.accessTokenReset.post': mocks.resetSiteAccessToken,
      'enterprise.webAppAuth.getWebAppWhitelistSubjects': mocks.accessSubjects,
      'enterprise.webAppAuth.updateWebAppWhitelistSubjects': mocks.updateAccess,
      'enterprise.webAppAuth.isUserAllowedToAccessWebApp': mocks.isUserAllowedToAccessWebApp,
    }),
  }
})

vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test/en${path}`,
}))

function createAppInfo(mode: AppMode): AppDetailWithSite {
  return createAppDetailFixture({
    access_mode: AccessMode.PUBLIC,
    api_base_url: 'https://api.example.test/v1',
    enable_site: true,
    icon: '🤖',
    icon_background: '#FFEAD5',
    icon_type: 'emoji',
    icon_url: null,
    id: 'app-1',
    mode,
    site: createAppSiteFixture({
      access_token: 'site-code',
      app_base_url: 'https://site.example.test',
    }),
  })
}

function renderCard(
  mode: AppMode,
  availability: 'available' | 'loading' | 'unavailable' = 'available',
  workflow?: PublishedWorkflow,
  {
    accessMode = AccessMode.PUBLIC,
    appOverrides = {},
    canManageAccessPoint = true,
    showAccessControl = true,
  }: {
    accessMode?: AccessMode | null
    appOverrides?: Partial<AppDetailWithSite>
    canManageAccessPoint?: boolean
    showAccessControl?: boolean
  } = {},
) {
  mocks.appInfo = { ...createAppInfo(mode), ...appOverrides, access_mode: accessMode }
  const queryClient = createTestQueryClient()
  seedAccountProfileQuery(queryClient)
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
    { ...createAppInfo(mode), ...appOverrides, access_mode: accessMode },
  )
  seedSystemFeatures(queryClient, {
    webapp_auth: { enabled: showAccessControl },
  })

  return render(
    <QueryClientProvider client={queryClient}>
      <QueryConnectedWebAppCard
        availability={availability}
        canManageAccessPoint={canManageAccessPoint}
        showAccessControl={showAccessControl}
        workflow={workflow}
      />
    </QueryClientProvider>,
  )
}

function QueryConnectedWebAppCard({
  availability,
  canManageAccessPoint,
  showAccessControl,
  workflow,
}: {
  availability: 'available' | 'loading' | 'unavailable'
  canManageAccessPoint: boolean
  showAccessControl: boolean
  workflow?: PublishedWorkflow
}) {
  const { data: appInfo } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: 'app-1' } } }),
  )
  if (!appInfo) return null

  return (
    <WebAppAccessPointCard
      appInfo={appInfo}
      availability={availability}
      canDeploy
      canManageAccessPoint={canManageAccessPoint}
      showAccessControl={showAccessControl}
      onSaveSiteConfig={vi.fn().mockResolvedValue(true)}
      workflow={workflow}
    />
  )
}

function createDeferredPromise<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((promiseResolve, promiseReject) => {
    resolve = promiseResolve
    reject = promiseReject
  })

  return { promise, reject, resolve }
}

const startNode: Node<{ variables: InputVar[] }> = {
  id: 'start',
  position: { x: 0, y: 0 },
  data: {
    title: 'Start',
    desc: '',
    type: BlockEnum.Start,
    variables: [
      {
        variable: 'secret',
        label: 'Secret',
        type: InputVarType.textInput,
        hide: true,
        required: true,
        default: '',
      },
    ],
  },
}

const workflowWithHiddenInput: NonNullable<PublishedWorkflow> = {
  conversation_variables: [],
  environment_variables: [],
  features: {},
  id: 'workflow-id',
  graph: {
    nodes: [startNode],
    edges: [],
  },
  created_at: 0,
  created_by: { id: 'user-id', name: 'User', email: 'user@example.com' },
  hash: 'workflow-hash',
  updated_at: 0,
  updated_by: { id: 'user-id', name: 'User', email: 'user@example.com' },
  tool_published: false,
  version: '1',
  marked_name: '',
  marked_comment: '',
  rag_pipeline_variables: [],
}

describe('WebAppAccessPointCard', () => {
  beforeEach(() => {
    mocks.getAppDetail.mockReset().mockImplementation(async () => mocks.appInfo)
    mocks.accessSubjects.mockResolvedValue({ groups: [], members: [] })
    mocks.updateAccess.mockResolvedValue({ result: 'success' })
    mocks.isUserAllowedToAccessWebApp.mockResolvedValue({ result: true })
    mocks.siteEnable.mockImplementation(async ({ body }) => {
      mocks.appInfo = { ...mocks.appInfo!, ...body }
      return mocks.appInfo
    })
    mocks.resetSiteAccessToken.mockImplementation(async () => {
      mocks.appInfo = {
        ...mocks.appInfo!,
        site: { ...mocks.appInfo!.site!, code: 'new-site-code', access_token: 'new-site-code' },
      }
      return {
        app_id: 'app-1',
        code: 'new-site-code',
        customize_token_strategy: 'not_allow',
        default_language: 'en-US',
        prompt_public: false,
        show_workflow_steps: false,
        title: 'App',
        use_icon_as_answer_icon: false,
      } satisfies AppSiteResponse
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('disables site actions when the app has no site', () => {
    renderCard('chat', 'available', undefined, { appOverrides: { site: null } })

    expect(screen.getByRole('button', { name: /settings\.settings/ })).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /studio\.accessPoint\.embedIntoSite/ }),
    ).toBeDisabled()
    expect(
      screen.queryByRole('link', { name: /studio\.accessPoint\.open/ }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('https://site.example.test/chat/')).not.toBeInTheDocument()
  })

  it('does not present an unknown access mode as public or allow launching', () => {
    renderCard('chat', 'available', undefined, { accessMode: null })

    expect(
      screen.queryByRole('button', { name: /accessControlDialog\.accessItems\.anyone/ }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('link', { name: /studio\.accessPoint\.open/ }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
  })

  it('disables Open and explains when the user cannot access the Web App', async () => {
    const user = userEvent.setup()
    mocks.isUserAllowedToAccessWebApp.mockResolvedValue({ result: false })
    renderCard('workflow', 'available', undefined, {
      accessMode: AccessMode.SPECIFIC_GROUPS_MEMBERS,
    })

    const openButton = screen.getByRole('button', { name: /studio\.accessPoint\.open/ })
    await user.hover(openButton)

    expect(await screen.findByText('app.noAccessPermission')).toBeVisible()
    expect(openButton).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: /settings\.settings/ })).toBeEnabled()
    expect(
      screen.getByRole('button', { name: /accessControlDialog\.accessItems\.specific/ }),
    ).toBeEnabled()
    expect(
      screen.queryByRole('link', { name: /studio\.accessPoint\.open/ }),
    ).not.toBeInTheDocument()
  })

  it('marks specific access as not set when no listed member is usable', async () => {
    mocks.accessSubjects.mockResolvedValue({ groups: [], members: [{ id: 'm', name: 'No Email' }] })
    renderCard('chat', 'available', undefined, {
      accessMode: AccessMode.SPECIFIC_GROUPS_MEMBERS,
    })

    expect(await screen.findByText('app.publishApp.notSet')).toBeInTheDocument()
  })

  it('does not mark specific access as not set once a usable member is listed', async () => {
    mocks.accessSubjects.mockResolvedValue({
      groups: [],
      members: [{ id: 'm', name: 'Mia', email: 'mia@example.com' }],
    })
    renderCard('chat', 'available', undefined, {
      accessMode: AccessMode.SPECIFIC_GROUPS_MEMBERS,
    })

    await waitFor(() => expect(mocks.accessSubjects).toHaveBeenCalled())
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)))
    expect(screen.queryByText('app.publishApp.notSet')).not.toBeInTheDocument()
  })

  it('keeps Open disabled until access is granted', async () => {
    const permission = createDeferredPromise<{ result: boolean }>()
    mocks.isUserAllowedToAccessWebApp.mockReturnValueOnce(permission.promise)
    renderCard('workflow')

    expect(screen.getByRole('button', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'aria-disabled',
      'true',
    )

    permission.resolve({ result: true })

    expect(await screen.findByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'href',
      `https://site.example.test${basePath}/workflow/site-code`,
    )
  })

  it('allows opening external-member Web Apps independently of platform access', () => {
    mocks.isUserAllowedToAccessWebApp.mockResolvedValue({ result: false })
    renderCard('workflow', 'available', undefined, {
      accessMode: AccessMode.EXTERNAL_MEMBERS,
    })

    expect(screen.getByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'href',
      `https://site.example.test${basePath}/workflow/site-code`,
    )
  })

  it('allows opening Web Apps without querying permissions when access control is disabled', () => {
    renderCard('chat', 'available', undefined, { showAccessControl: false })

    expect(screen.getByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'href',
      `https://site.example.test${basePath}/chat/site-code`,
    )
    expect(mocks.isUserAllowedToAccessWebApp).not.toHaveBeenCalled()
  })

  it('updates Open after saving Web App access permissions', async () => {
    const user = userEvent.setup()
    mocks.isUserAllowedToAccessWebApp.mockResolvedValue({ result: false })
    renderCard('chat', 'available', undefined, {
      accessMode: AccessMode.SPECIFIC_GROUPS_MEMBERS,
    })

    await user.click(
      screen.getByRole('button', { name: /accessControlDialog\.accessItems\.specific/ }),
    )
    const dialog = await screen.findByRole('dialog', { name: 'app.accessControlDialog.title' })
    expect(
      screen.getByRole('button', { name: /studio\.accessPoint\.open/, hidden: true }),
    ).toHaveAttribute('aria-disabled', 'true')
    await user.click(
      within(dialog).getByRole('radio', {
        name: 'app.accessControlDialog.accessItems.organization',
      }),
    )

    mocks.isUserAllowedToAccessWebApp.mockResolvedValue({ result: true })
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() =>
      expect(mocks.updateAccess).toHaveBeenCalledExactlyOnceWith({
        body: { appId: 'app-1', accessMode: AccessMode.ORGANIZATION },
      }),
    )
    expect(await screen.findByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'href',
      `https://site.example.test${basePath}/chat/site-code`,
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it.each(['workflow', 'completion'] as const)(
    'does not offer Embed into site for %s apps',
    (mode) => {
      renderCard(mode)

      expect(screen.queryByRole('button', { name: /embedIntoSite/ })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /customize\.entry/ })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /settings\.settings/ })).toBeInTheDocument()
    },
  )

  it('keeps Embed into site for non-workflow Web apps', async () => {
    const user = userEvent.setup()
    renderCard('chat')

    await user.click(screen.getByRole('button', { name: /embedIntoSite/ }))

    expect(
      screen.getByRole('dialog', { name: 'appOverview.overview.appInfo.embedded.title' }),
    ).toBeInTheDocument()
  })

  it('keeps site status changes behind Access Point management permission', async () => {
    const user = userEvent.setup()
    renderCard('chat', 'available', undefined, { canManageAccessPoint: false })

    await user.click(screen.getByRole('switch'))

    expect(mocks.siteEnable).not.toHaveBeenCalled()
  })

  it('updates the regenerated link before the detail refresh completes', async () => {
    const user = userEvent.setup()
    const refresh = createDeferredPromise<AppDetailWithSite | null>()
    mocks.getAppDetail.mockReturnValueOnce(refresh.promise)
    renderCard('chat')

    await user.click(screen.getByRole('button', { name: /overview\.appInfo\.regenerate/ }))
    await user.click(screen.getByRole('button', { name: /operation\.confirm/ }))

    try {
      await waitFor(() => {
        expect(mocks.getAppDetail).toHaveBeenCalledOnce()
        expect(screen.queryByRole('button', { name: /operation\.confirm/ })).not.toBeInTheDocument()
      })
      expect(mocks.resetSiteAccessToken.mock.calls[0]?.[0]).toEqual({
        params: { app_id: 'app-1' },
      })
      expect(screen.getByRole('button', { name: /overview\.appInfo\.regenerate/ })).toBeEnabled()
      expect(screen.getByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
        'href',
        `https://site.example.test${basePath}/chat/new-site-code`,
      )
    } finally {
      await act(async () => refresh.resolve(mocks.appInfo))
    }
  })

  it('allows cancel before confirming, holds the regenerate confirmation open while pending, and returns focus on success', async () => {
    const user = userEvent.setup()
    const request = createDeferredPromise<AppSiteResponse>()
    mocks.resetSiteAccessToken.mockReturnValueOnce(request.promise)
    renderCard('chat')

    const regenerate = screen.getByRole('button', { name: /overview\.appInfo\.regenerate/ })
    await user.click(regenerate)
    await user.click(
      within(
        screen.getByRole('alertdialog', { name: 'appOverview.overview.appInfo.regenerate' }),
      ).getByRole('button', { name: 'common.operation.cancel' }),
    )
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(mocks.resetSiteAccessToken).not.toHaveBeenCalled()

    await user.click(regenerate)

    const dialogElement = screen.getByRole('alertdialog', {
      name: 'appOverview.overview.appInfo.regenerate',
    })
    const dialog = within(dialogElement)
    const confirm = dialog.getByRole('button', { name: 'common.operation.confirm' })
    const cancel = dialog.getByRole('button', { name: 'common.operation.cancel' })

    confirm.focus()
    await act(async () => {
      confirm.click()
      confirm.click()
    })

    await waitFor(() => expect(confirm).toHaveAttribute('aria-disabled', 'true'))
    expect(mocks.resetSiteAccessToken).toHaveBeenCalledExactlyOnceWith({
      params: { app_id: 'app-1' },
    })
    expect(confirm).toHaveFocus()
    expect(cancel).toBeDisabled()
    expect(
      screen.getByRole('button', { name: 'common.operation.copy', hidden: true }),
    ).toBeDisabled()

    await user.keyboard('{Enter}{Escape}')
    await user.click(cancel)
    expect(
      screen.getByRole('alertdialog', { name: 'appOverview.overview.appInfo.regenerate' }),
    ).toBeInTheDocument()
    expect(mocks.resetSiteAccessToken).toHaveBeenCalledTimes(1)
    expect(confirm).toHaveFocus()

    mocks.appInfo = {
      ...mocks.appInfo!,
      site: { ...mocks.appInfo!.site!, code: 'new-site-code', access_token: 'new-site-code' },
    }
    await act(async () =>
      request.resolve({
        app_id: 'app-1',
        code: 'new-site-code',
        customize_token_strategy: 'not_allow',
        default_language: 'en-US',
        prompt_public: false,
        show_workflow_steps: false,
        title: 'App',
        use_icon_as_answer_icon: false,
      }),
    )

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    await waitFor(() => expect(regenerate).toHaveFocus())
    expect(screen.getByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'href',
      `https://site.example.test${basePath}/chat/new-site-code`,
    )
  })

  it('keeps the regenerate confirmation open on failure and closes after a successful retry', async () => {
    const user = userEvent.setup()
    const failed = createDeferredPromise<AppSiteResponse>()
    const retry = createDeferredPromise<AppSiteResponse>()
    mocks.resetSiteAccessToken
      .mockReturnValueOnce(failed.promise)
      .mockReturnValueOnce(retry.promise)
    renderCard('chat')

    const regenerate = screen.getByRole('button', { name: /overview\.appInfo\.regenerate/ })
    await user.click(regenerate)

    const dialog = within(
      screen.getByRole('alertdialog', { name: 'appOverview.overview.appInfo.regenerate' }),
    )
    const confirm = dialog.getByRole('button', { name: 'common.operation.confirm' })
    const cancel = dialog.getByRole('button', { name: 'common.operation.cancel' })

    await user.click(confirm)
    await act(async () => failed.reject(new Error('Reset failed')))

    await waitFor(() => expect(confirm).not.toHaveAttribute('aria-disabled', 'true'))
    expect(toast.error).toHaveBeenCalledExactlyOnceWith('Reset failed')
    expect(
      screen.getByRole('alertdialog', { name: 'appOverview.overview.appInfo.regenerate' }),
    ).toBeInTheDocument()
    expect(cancel).toBeEnabled()
    expect(confirm).toHaveFocus()

    await user.keyboard('{Enter}')
    await waitFor(() => expect(mocks.resetSiteAccessToken).toHaveBeenCalledTimes(2))
    expect(mocks.resetSiteAccessToken.mock.calls[1]?.[0]).toEqual({
      params: { app_id: 'app-1' },
    })

    mocks.appInfo = {
      ...mocks.appInfo!,
      site: {
        ...mocks.appInfo!.site!,
        code: 'retried-site-code',
        access_token: 'retried-site-code',
      },
    }
    await act(async () =>
      retry.resolve({
        app_id: 'app-1',
        code: 'retried-site-code',
        customize_token_strategy: 'not_allow',
        default_language: 'en-US',
        prompt_public: false,
        show_workflow_steps: false,
        title: 'App',
        use_icon_as_answer_icon: false,
      }),
    )

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    await waitFor(() => expect(regenerate).toHaveFocus())
    expect(screen.getByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'href',
      `https://site.example.test${basePath}/chat/retried-site-code`,
    )
  })

  it('keeps generated mutation failures inside the card owner', async () => {
    const user = userEvent.setup()
    const error = new Error('request failed')
    mocks.siteEnable.mockRejectedValueOnce(error)
    renderCard('chat')

    await user.click(screen.getByRole('switch'))

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('request failed')
    })
  })

  it('passes hidden Chatflow inputs to the embed dialog', async () => {
    const user = userEvent.setup()
    renderCard('advanced-chat', 'available', workflowWithHiddenInput)

    await user.click(screen.getByRole('button', { name: /embedIntoSite/ }))

    await user.click(screen.getByRole('button', { name: /hiddenInputs.title/ }))
    expect(screen.getByLabelText('Secret')).toBeInTheDocument()
  })

  it('configures hidden workflow inputs before opening the Web App', async () => {
    const user = userEvent.setup()
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    renderCard('workflow', 'available', workflowWithHiddenInput)

    await user.click(screen.getByRole('button', { name: /operation\.config/ }))
    await user.type(screen.getByLabelText('Secret'), 'top-secret')
    await user.click(screen.getByRole('button', { name: /overview\.appInfo\.launch/ }))

    await waitFor(() => {
      expect(openSpy).toHaveBeenCalledWith(
        `https://site.example.test${basePath}/workflow/site-code?secret=top-secret`,
        '_blank',
      )
    })
  })

  it('allows configuring workflow inputs but prevents launching without Web App access', async () => {
    const user = userEvent.setup()
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    mocks.isUserAllowedToAccessWebApp.mockResolvedValue({ result: false })
    renderCard('workflow', 'available', workflowWithHiddenInput, {
      accessMode: AccessMode.SPECIFIC_GROUPS_MEMBERS,
    })

    const configButton = screen.getByRole('button', { name: /operation\.config/ })
    expect(configButton).toBeEnabled()
    await user.click(configButton)
    await user.type(screen.getByLabelText('Secret'), 'top-secret')

    const launchButton = screen.getByRole('button', { name: /overview\.appInfo\.launch/ })
    expect(launchButton).toBeDisabled()
    await user.click(launchButton)
    await user.keyboard('{Enter}')

    expect(openSpy).not.toHaveBeenCalled()
  })

  it('shows loading without reporting an environment failure', () => {
    renderCard('workflow', 'loading')

    const card = screen.getByRole('region', { name: /webApp\.title/ })
    expect(card).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByText('common.loading')).toBeInTheDocument()
    expect(
      screen.queryByText('deployments.health.ENVIRONMENT_STATUS_FAILED'),
    ).not.toBeInTheDocument()
  })

  it('does not announce an unavailable access control entry as loading', () => {
    renderCard('workflow', 'unavailable')

    const card = screen.getByRole('region', { name: /webApp\.title/ })
    expect(within(card).queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
  })

  it('optimistically serializes status changes without a success toast', async () => {
    const user = userEvent.setup()
    const firstToggle = createDeferredPromise<{ enable_site: boolean }>()
    const secondToggle = createDeferredPromise<{ enable_site: boolean }>()
    mocks.siteEnable
      .mockReturnValueOnce(firstToggle.promise)
      .mockReturnValueOnce(secondToggle.promise)
    renderCard('chat')

    const accessSwitch = screen.getByRole('switch')
    await user.click(accessSwitch)

    expect(accessSwitch).toHaveAttribute('aria-checked', 'false')
    expect(mocks.siteEnable).toHaveBeenCalledExactlyOnceWith({
      params: { app_id: 'app-1' },
      body: { enable_site: false },
    })

    await user.click(accessSwitch)

    expect(accessSwitch).toHaveAttribute('aria-checked', 'true')
    expect(mocks.siteEnable).toHaveBeenCalledTimes(1)
    expect(
      screen.queryByRole('link', { name: /studio\.accessPoint\.open/ }),
    ).not.toBeInTheDocument()

    firstToggle.resolve({ enable_site: false })

    await waitFor(() => {
      expect(mocks.siteEnable).toHaveBeenCalledTimes(2)
    })
    expect(mocks.siteEnable.mock.calls[1]?.[0]).toEqual({
      body: { enable_site: true },
      params: { app_id: 'app-1' },
    })

    secondToggle.resolve({ enable_site: true })

    await screen.findByRole('link', { name: /studio\.accessPoint\.open/ })
    expect(accessSwitch).toHaveAttribute('aria-checked', 'true')
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('disables Web App management actions without Access Point management', async () => {
    const user = userEvent.setup()
    renderCard('chat', 'available', undefined, { canManageAccessPoint: false })

    expect(screen.getByRole('switch')).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: /embedIntoSite/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /customize\.entry/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: /settings\.settings/ })).toBeDisabled()
    const regenerate = screen.getByRole('button', { name: /regenerate/ })
    expect(regenerate).toHaveAttribute('aria-disabled', 'true')
    await user.click(regenerate)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(await screen.findByRole('link', { name: /studio\.accessPoint\.open/ })).toHaveAttribute(
      'href',
      `https://site.example.test${basePath}/chat/site-code`,
    )
    expect(
      screen.getByRole('button', { name: /accessControlDialog\.accessItems\.anyone/ }),
    ).toBeDisabled()
  })
})
