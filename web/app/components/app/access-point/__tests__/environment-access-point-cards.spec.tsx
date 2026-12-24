import type { AppMode } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactElement } from 'react'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { seedFeatures, seedSystemFeatures } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { render } from '@/test/console/render'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { createTestQueryClient } from '@/test/query-client'
import { EnvironmentServiceApiCard } from '../deployed-environment-access-points/environment-service-api-card'
import { EnvironmentWebAppCard } from '../deployed-environment-access-points/environment-web-app-card'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

const mocks = vi.hoisted(() => ({
  getApp: vi.fn(),
  getApi: vi.fn(),
  updateAppSite: vi.fn(),
  getSite: vi.fn(),
  getSubjects: vi.fn(),
  resetSite: vi.fn(),
  updateApi: vi.fn(),
  updateSite: vi.fn(),
  environmentAccessControlProps: vi.fn(),
  apiKeyButtonProps: vi.fn(),
  toast: vi.fn(),
}))

let mockAppMode: AppMode = 'workflow'

vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test/en${path}`,
}))

vi.mock('@/app/components/base/app-icon', () => ({
  default: () => <div aria-label="app-icon" />,
}))

// These independently tested children do not own the Settings form or its save/query lifecycle.
vi.mock('../deployed-environment-access-points/environment-access-control', () => ({
  EnvironmentAccessControl: (props: {
    appId: string
    environmentId: string
    accessMode: string
    canManage: boolean
  }) => {
    mocks.environmentAccessControlProps(props)
    return <div role="dialog" aria-label="environment access mode" />
  },
}))

vi.mock(
  '@/app/components/app/access-point/deployed-environment-access-points/environment-api-key-button',
  () => ({
    EnvironmentApiKeyButton: (props: {
      apiKeyCount?: number
      appId: string
      canManage: boolean
      disabled?: boolean
      environmentId?: string
    }) => {
      mocks.apiKeyButtonProps(props)
      return (
        <button type="button" disabled={!props.canManage || props.disabled}>
          environment-api-keys
        </button>
      )
    },
  }),
)

vi.mock('@/app/notifications', () => {
  const toast = (...args: unknown[]) => mocks.toast(...args)
  toast.error = vi.fn()
  toast.success = vi.fn()
  return { toast }
})

const environmentParams = {
  app_id: 'app-1',
  environment_id: 'staging',
}

const site = {
  access_mode: 'private',
  app_base_url: 'https://site.example.test',
  code: 'site-code',
  enabled: true,
}

const api = {
  api_key_count: 3,
  base_url: 'https://api.example.test/v1',
  enabled: true,
}

function createEnvironmentApp(siteOverrides: Parameters<typeof createAppSiteFixture>[0] = {}) {
  return createAppDetailFixture({
    mode: mockAppMode,
    site: createAppSiteFixture({
      access_token: 'built-in-code',
      app_base_url: 'https://built-in.example.test',
      ...siteOverrides,
    }),
  })
}

function renderCard(ui: ReactElement, queryClient = createTestQueryClient()) {
  seedFeatures(queryClient, { webapp_copyright_enabled: true })
  seedSystemFeatures(queryClient, { webapp_auth: { enabled: true } })
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
    createEnvironmentApp(),
  )

  return render(
    <NuqsTestingAdapter>
      <QueryClientTestProvider queryClient={queryClient}>{ui}</QueryClientTestProvider>
    </NuqsTestingAdapter>,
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

// Keep HTTP mocked through Testing Library's asynchronous cleanup.
afterAll(() => vi.unstubAllGlobals())

describe('environment access point cards', () => {
  beforeEach(() => {
    mockAppMode = 'workflow'
    mocks.toast.mockReset()
    mocks.getApp.mockReset().mockResolvedValue(createEnvironmentApp())
    mocks.updateAppSite.mockReset().mockImplementation(({ params, body }) =>
      Promise.resolve({
        app_id: params.app_id,
        customize_token_strategy: 'not_allow',
        default_language: body.default_language ?? 'en-US',
        prompt_public: body.prompt_public ?? false,
        show_workflow_steps: body.show_workflow_steps ?? false,
        title: body.title ?? 'App',
        use_icon_as_answer_icon: body.use_icon_as_answer_icon ?? false,
      }),
    )
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = new Request(input, init)
      const path = new URL(request.url).pathname
      const appMatch = /^\/console\/api\/apps\/([^/]+)(?:\/(site))?$/.exec(path)
      if (appMatch && request.method === 'GET' && !appMatch[2])
        return Response.json(await mocks.getApp({ params: { app_id: appMatch[1] } }))
      if (appMatch?.[2] === 'site' && request.method === 'POST')
        return Response.json(
          await mocks.updateAppSite({
            params: { app_id: appMatch[1] },
            body: await request.json(),
          }),
        )
      const match = /\/enterprise\/app-deploy\/apps\/([^/]+)\/environments\/([^/]+)\/(.+)$/.exec(
        path,
      )
      if (!match) throw new Error(`Unexpected request: ${request.method} ${path}`)
      const params = { app_id: match[1], environment_id: match[2] }
      let data: unknown
      switch (`${request.method} ${match[3]}`) {
        case 'GET api':
          data = await mocks.getApi({ params })
          break
        case 'GET site':
          data = await mocks.getSite({ params })
          break
        case 'GET webapp/subjects':
          data = await mocks.getSubjects({ params })
          break
        case 'POST site/access-token-reset':
          data = await mocks.resetSite({ params })
          break
        case 'PATCH api':
          data = await mocks.updateApi({ params, body: await request.json() })
          break
        case 'PATCH site':
          data = await mocks.updateSite({ params, body: await request.json() })
          break
        default:
          throw new Error(`Unexpected request: ${request.method} ${path}`)
      }
      return Response.json(data)
    })
    mocks.getApi.mockResolvedValue(api)
    mocks.getSite.mockResolvedValue(site)
    mocks.getSubjects.mockResolvedValue({
      subjects: [
        {
          account_data: {
            email: 'ada@example.com',
            id: 'account-1',
            name: 'Ada',
          },
          subject_id: 'account-1',
          subject_type: 'account',
        },
      ],
    })
    mocks.resetSite.mockResolvedValue({
      ...site,
      code: 'regenerated-code',
    })
    mocks.updateApi.mockResolvedValue({
      ...api,
      enabled: false,
    })
    mocks.updateSite.mockResolvedValue({
      ...site,
      enabled: false,
    })
  })

  it.each(['site', 'api'] as const)(
    'keeps the saved %s status when reopening an environment without changing another environment',
    async (target) => {
      const user = userEvent.setup()
      const queryClient = createTestQueryClient()
      const card = (environmentId: string) =>
        target === 'site' ? (
          <EnvironmentWebAppCard appId="app-1" environmentId={environmentId} canManageAccessPoint />
        ) : (
          <EnvironmentServiceApiCard
            appId="app-1"
            environmentId={environmentId}
            canManageAccessPoint
          />
        )

      const staging = renderCard(card('staging'), queryClient)
      const toggle = await screen.findByRole('switch')
      expect(toggle).toHaveAttribute('aria-checked', 'true')
      await user.click(toggle)
      await waitFor(() =>
        expect(target === 'site' ? mocks.updateSite : mocks.updateApi).toHaveBeenCalled(),
      )
      staging.unmount()

      const production = renderCard(card('production'), queryClient)
      expect(await screen.findByRole('switch')).toHaveAttribute('aria-checked', 'true')
      production.unmount()

      renderCard(card('staging'), queryClient)
      expect(await screen.findByRole('switch')).toHaveAttribute('aria-checked', 'false')
    },
  )

  it('sends a chatflow app to the chat web app shell', async () => {
    mockAppMode = 'advanced-chat'

    renderCard(<EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />)

    expect(await screen.findByText(/environment\/chat\/site-code/)).toHaveTextContent(
      'https://site.example.test/environment/chat/site-code',
    )
  })

  it('renders the real environment Web app URL and workflow actions without Embed', async () => {
    renderCard(<EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />)

    expect(await screen.findByText(/environment\/workflow\/site-code/)).toHaveTextContent(
      'https://site.example.test/environment/workflow/site-code',
    )
    expect(
      await screen.findByRole('button', {
        name: /accessControlDialog\.accessItems\.specific/,
      }),
    ).toBeEnabled()
    expect(screen.queryByRole('button', { name: /embedIntoSite/ })).not.toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /customize\.entry/ })).toBeEnabled(),
    )
    expect(screen.getByRole('button', { name: /settings\.settings/ })).toBeEnabled()
  })

  it('renders authenticated external users as the environment Web app access mode', async () => {
    mocks.getSite.mockResolvedValue({
      ...site,
      access_mode: 'sso_verified',
    })

    renderCard(<EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />)

    expect(
      await screen.findByRole('button', {
        name: /accessControlDialog\.accessItems\.external/,
      }),
    ).toBeEnabled()
  })

  it('shows loading until the environment Web app becomes available', async () => {
    const pending = createDeferredPromise<typeof site>()
    mocks.getSite.mockReturnValue(pending.promise)

    renderCard(<EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />)

    const card = screen.getByRole('region', { name: /webApp\.title/ })
    expect(card).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByText('common.loading')).toBeInTheDocument()
    expect(
      screen.queryByText('deployments.health.ENVIRONMENT_STATUS_FAILED'),
    ).not.toBeInTheDocument()
    pending.resolve(site)
    expect(await screen.findByRole('link', { name: /studio\.accessPoint\.open/ })).toBeEnabled()
    expect(card).not.toHaveAttribute('aria-busy', 'true')
  })

  it('does not announce the access control placeholder as loading after the Site query fails', async () => {
    mocks.getSite.mockRejectedValueOnce(new Error('Site unavailable'))

    renderCard(<EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />)

    const card = screen.getByRole('region', { name: /webApp\.title/ })
    await screen.findAllByText('deployments.health.ENVIRONMENT_STATUS_FAILED')
    expect(within(card).queryByRole('status', { name: 'common.loading' })).not.toBeInTheDocument()
  })

  it('uses environment Site mutations for status and URL reset, and opens its access container', async () => {
    const user = userEvent.setup()
    renderCard(<EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />)

    const accessModeButton = await screen.findByRole('button', {
      name: /accessControlDialog\.accessItems\.specific/,
    })
    await user.click(accessModeButton)
    await waitFor(() => {
      expect(mocks.environmentAccessControlProps).toHaveBeenLastCalledWith(
        expect.objectContaining({
          appId: 'app-1',
          environmentId: 'staging',
          accessMode: 'private',
          canManage: true,
        }),
      )
    })

    await user.click(screen.getByRole('button', { name: /regenerate/ }))
    await user.click(screen.getByRole('button', { name: /operation\.confirm/ }))

    await waitFor(() => {
      expect(mocks.resetSite.mock.calls[0]?.[0]).toEqual({
        params: environmentParams,
      })
    })

    await user.click(screen.getByRole('switch'))

    await waitFor(() => {
      expect(mocks.updateSite.mock.calls[0]?.[0]).toEqual({
        body: {
          enabled: false,
        },
        params: environmentParams,
      })
    })
  })

  it('optimistically serializes environment Web app changes without a success toast', async () => {
    const user = userEvent.setup()
    const firstToggle = createDeferredPromise<typeof site>()
    const secondToggle = createDeferredPromise<typeof site>()
    mocks.updateSite
      .mockReturnValueOnce(firstToggle.promise)
      .mockReturnValueOnce(secondToggle.promise)
    renderCard(<EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />)

    const accessSwitch = await screen.findByRole('switch')
    await user.click(accessSwitch)

    expect(accessSwitch).toHaveAttribute('aria-checked', 'false')
    expect(mocks.updateSite).toHaveBeenCalledTimes(1)

    await user.click(accessSwitch)

    expect(accessSwitch).toHaveAttribute('aria-checked', 'true')
    expect(mocks.updateSite).toHaveBeenCalledTimes(1)

    firstToggle.resolve({ ...site, enabled: false })

    await waitFor(() => {
      expect(mocks.updateSite).toHaveBeenCalledTimes(2)
    })
    expect(mocks.updateSite.mock.calls[1]?.[0]).toEqual({
      body: { enabled: true },
      params: environmentParams,
    })

    secondToggle.resolve({ ...site, enabled: true })

    await screen.findByRole('link', { name: /studio\.accessPoint\.open/ })
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('opens Customize and Settings with environment endpoint data', async () => {
    const user = userEvent.setup()
    const queryClient = createTestQueryClient()
    mocks.updateAppSite.mockImplementation(async ({ params, body }) => {
      mocks.getApp.mockResolvedValue(createEnvironmentApp({ title: body.title }))
      return {
        app_id: params.app_id,
        customize_token_strategy: 'not_allow',
        default_language: body.default_language,
        prompt_public: body.prompt_public,
        show_workflow_steps: body.show_workflow_steps,
        title: body.title,
        use_icon_as_answer_icon: body.use_icon_as_answer_icon,
      }
    })
    renderCard(
      <EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint />,
      queryClient,
    )

    await screen.findByText(/environment\/workflow\/site-code/)
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /customize\.entry/ })).toBeEnabled(),
    )
    await user.click(screen.getByRole('button', { name: /customize\.entry/ }))
    expect(
      screen.getByRole('dialog', { name: 'appOverview.overview.appInfo.customize.title' }),
    ).toHaveTextContent('https://api.example.test/v1')

    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: /settings\.settings/ }))
    const settings = await screen.findByRole('dialog', {
      name: 'appOverview.overview.appInfo.settings.title',
    })
    const title = within(settings).getByRole('textbox', {
      name: 'appOverview.overview.appInfo.settings.webName',
    })
    await user.clear(title)
    await user.type(title, 'Environment portal')
    await user.click(within(settings).getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() =>
      expect(mocks.updateAppSite).toHaveBeenCalledExactlyOnceWith({
        params: { app_id: 'app-1' },
        body: {
          chat_color_theme: '',
          chat_color_theme_inverted: false,
          copyright: '',
          custom_disclaimer: '',
          default_language: 'en-US',
          description: '',
          icon: null,
          icon_background: null,
          icon_type: null,
          input_placeholder: '',
          privacy_policy: '',
          prompt_public: false,
          show_workflow_steps: false,
          title: 'Environment portal',
          use_icon_as_answer_icon: false,
        },
      }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const appKey = consoleQuery.apps.byAppId.get.queryKey({
      input: { params: { app_id: 'app-1' } },
    })
    await waitFor(() =>
      expect(queryClient.getQueryData(appKey)?.site?.title).toBe('Environment portal'),
    )

    await user.click(screen.getByRole('button', { name: /settings\.settings/ }))
    const reopenedSettings = await screen.findByRole('dialog', {
      name: 'appOverview.overview.appInfo.settings.title',
    })
    expect(
      within(reopenedSettings).getByRole('textbox', {
        name: 'appOverview.overview.appInfo.settings.webName',
      }),
    ).toHaveValue('Environment portal')
  })

  it('keeps view actions available while disabling deployed Web App management', async () => {
    const user = userEvent.setup()
    renderCard(
      <EnvironmentWebAppCard appId="app-1" environmentId="staging" canManageAccessPoint={false} />,
    )

    expect(await screen.findByRole('switch')).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('link', { name: /studio\.accessPoint\.open/ })).toBeEnabled()
    const regenerate = screen.getByRole('button', { name: /regenerate/ })
    expect(regenerate).toHaveAttribute('aria-disabled', 'true')
    await user.click(regenerate)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /customize\.entry/ })).toBeDisabled()
    expect(
      screen.getByRole('button', { name: /accessControlDialog\.accessItems\.specific/ }),
    ).toBeDisabled()
    expect(screen.getByRole('button', { name: /settings\.settings/ })).toBeDisabled()
  })

  it('renders the real Service API endpoint, environment keys entry, docs entry, and API toggle', async () => {
    const user = userEvent.setup()
    renderCard(
      <EnvironmentServiceApiCard appId="app-1" environmentId="staging" canManageAccessPoint />,
    )

    expect(await screen.findByText(api.base_url)).toBeInTheDocument()
    expect(mocks.apiKeyButtonProps).toHaveBeenLastCalledWith(
      expect.objectContaining({
        apiKeyCount: 3,
        appId: 'app-1',
        canManage: true,
        environmentId: 'staging',
      }),
    )
    expect(screen.getByRole('button', { name: 'environment-api-keys' })).toBeInTheDocument()
    const apiReferenceLink = screen.getByRole('link', { name: /apiInfo\.doc/ })
    expect(apiReferenceLink).toHaveAttribute(
      'href',
      'https://docs.example.test/en/api-reference/guides/workflow',
    )
    expect(apiReferenceLink).toHaveAttribute('target', '_blank')
    expect(apiReferenceLink).toHaveAttribute('rel', 'noopener noreferrer')

    await user.click(screen.getByRole('switch'))

    await waitFor(() => {
      expect(mocks.updateApi.mock.calls[0]?.[0]).toEqual({
        body: {
          enabled: false,
        },
        params: environmentParams,
      })
    })
  })

  it('rolls back a failed environment Service API change and shows only an error toast', async () => {
    const user = userEvent.setup()
    const toggle = createDeferredPromise<typeof api>()
    mocks.updateApi.mockReturnValueOnce(toggle.promise)
    renderCard(
      <EnvironmentServiceApiCard appId="app-1" environmentId="staging" canManageAccessPoint />,
    )

    await screen.findByText(api.base_url)
    const accessSwitch = screen.getByRole('switch')
    await user.click(accessSwitch)

    expect(accessSwitch).toHaveAttribute('aria-checked', 'false')

    toggle.reject(new Error('request failed'))

    await waitFor(() => {
      expect(accessSwitch).toHaveAttribute('aria-checked', 'true')
    })
    expect(toast.error).toHaveBeenCalledWith('request failed')
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('keeps environment API keys and external documentation available when the API is stopped', async () => {
    mocks.getApi.mockResolvedValue({
      ...api,
      enabled: false,
    })

    renderCard(
      <EnvironmentServiceApiCard appId="app-1" environmentId="staging" canManageAccessPoint />,
    )

    await screen.findByText(api.base_url)
    expect(await screen.findByRole('button', { name: 'environment-api-keys' })).toBeEnabled()
    const apiReferenceLink = screen.getByRole('link', { name: /apiInfo\.doc/ })
    expect(apiReferenceLink).toHaveAttribute(
      'href',
      'https://docs.example.test/en/api-reference/guides/workflow',
    )
  })

  it('distinguishes the Service API loading and failed query states', async () => {
    mocks.getApi.mockRejectedValue(new Error('API unavailable'))

    renderCard(
      <EnvironmentServiceApiCard appId="app-1" environmentId="staging" canManageAccessPoint />,
    )

    const card = screen.getByRole('region', { name: /serviceApi\.title/ })
    expect(card).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByText('common.loading')).toBeInTheDocument()
    expect(
      screen.queryByText('deployments.health.ENVIRONMENT_STATUS_FAILED'),
    ).not.toBeInTheDocument()

    expect(await screen.findAllByText('deployments.health.ENVIRONMENT_STATUS_FAILED')).toHaveLength(
      2,
    )
    expect(card).not.toHaveAttribute('aria-busy')
    expect(screen.queryByText('common.loading')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'environment-api-keys' })).toBeDisabled()
    expect(screen.getByRole('button', { name: /apiInfo\.doc/ })).toBeDisabled()
  })

  it('disables deployed Service API management without Access Point management', async () => {
    renderCard(
      <EnvironmentServiceApiCard
        appId="app-1"
        environmentId="staging"
        canManageAccessPoint={false}
      />,
    )

    expect(await screen.findByText(api.base_url)).toBeInTheDocument()
    expect(screen.getByRole('switch')).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: 'environment-api-keys' })).toBeDisabled()
    expect(screen.getByRole('link', { name: /apiInfo\.doc/ })).toBeEnabled()
    expect(mocks.apiKeyButtonProps).toHaveBeenLastCalledWith(
      expect.objectContaining({ canManage: false }),
    )
  })
})
