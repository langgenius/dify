import type {
  LoginStatusResponse,
  WebAppParametersResponse,
} from '@dify/contracts/api/web/types.gen'
import type { ReactNode } from 'react'
import type { AppData, AppMeta } from '@/models/share'
import type { WebAppAddress } from '@/service/webapp-address'
import { QueryClient, QueryClientProvider, skipToken } from '@tanstack/react-query'
import { renderHook, render as renderViewWithoutRouter, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import SignIn from '@/app/components/share/sign-in'
import { useWebAppEntry } from '@/app/components/share/webapp-entry'
import { useWebAppStore } from '@/context/web-app-context'
import { usePreviousWebAppLanguage } from '@/features/app-access-error/locale'
import { expireWebAppAccountSession, getWebAppLoginMode, webAppLogout } from '@/service/webapp-auth'
import { seedSystemFeatures } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import AuthenticatedLayout from '../authenticated-layout'

const navigation = createTestNavigation({ url: '/workflow/share-code' })
const renderView = createRouterTestRenderer(renderViewWithoutRouter, navigation)

type QueryState<TData> = {
  data?: TData
  error?: Error | null
  isLoading: boolean
  isFetching: boolean
}

type UserCanAccessApp = {
  result: boolean
}

type EntryParameters = Pick<
  WebAppParametersResponse,
  | 'user_input_form'
  | 'account_login_enabled'
  | 'console_web_url'
  | 'allow_anonymous_end_user_auth'
  | 'connection_revision'
  | 'requires_end_user_connections'
  | 'connection_requirements'
>

const makeParameters = (): EntryParameters => ({
  user_input_form: [],
  account_login_enabled: true,
  console_web_url: '',
  allow_anonymous_end_user_auth: true,
  connection_revision: 'workflow-id',
  requires_end_user_connections: false,
  connection_requirements: [],
})

const webAppAddress: WebAppAddress = { kind: 'default', code: 'share-code' }
let queryClient: QueryClient
const render = (ui: ReactNode) =>
  renderView(ui, {
    wrapper: ({ children }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  })

const appInfoQueryState: QueryState<AppData> = {
  data: {
    app_id: 'app-id',
    custom_config: null,
    site: {
      title: 'Workflow App',
    },
  },
  error: null,
  isLoading: false,
  isFetching: false,
}

const appParamsQueryState: QueryState<EntryParameters> = {
  data: makeParameters(),
  error: null,
  isLoading: false,
  isFetching: false,
}

const appMetaQueryState: QueryState<AppMeta> = {
  data: {
    tool_icons: {},
  },
  error: null,
  isLoading: false,
  isFetching: false,
}

const userCanAccessAppQueryState: QueryState<UserCanAccessApp> = {
  data: {
    result: true,
  },
  error: null,
  isLoading: false,
  isFetching: false,
}

const accountStatusQueryState: QueryState<LoginStatusResponse> = {
  data: { logged_in: false, app_logged_in: true },
  error: null,
  isLoading: false,
  isFetching: false,
}

const webAppQueryStates: Record<string, QueryState<unknown>> = {
  appInfo: appInfoQueryState,
  appMeta: appMetaQueryState,
  appParams: appParamsQueryState,
  accountStatus: accountStatusQueryState,
  permission: userCanAccessAppQueryState,
}

vi.mock('@tanstack/react-query', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@tanstack/react-query')>()),
  useQuery: (options: { queryKey: readonly string[] }) => webAppQueryStates[options.queryKey[0]!],
}))

vi.mock('@/service/share-queries', () => ({
  webAppInfoQueryOptions: () => ({ queryKey: ['appInfo'] }),
  webAppParamsQueryOptions: () => ({ queryKey: ['appParams'] }),
  webAppAccountStatusQueryOptions: () => ({ queryKey: ['accountStatus'] }),
  webAppMetaQueryOptions: () => ({ queryKey: ['appMeta'] }),
}))

const permissionQueryOptions = vi.hoisted(() => vi.fn())

vi.mock('@/service/webapp', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/webapp')>()
  return {
    ...actual,
    webAppQuery: {
      ...actual.webAppQuery,
      webapp: {
        permission: {
          get: {
            queryOptions: (options: unknown) => {
              permissionQueryOptions(options)
              return { queryKey: ['permission'] }
            },
          },
        },
      },
    },
  }
})

vi.mock('@/service/webapp-auth', () => ({
  webAppLogout: vi.fn(),
  getWebAppAccessToken: () => '',
  getWebAppLoginMode: vi.fn(() => 'console'),
  expireWebAppAccountSession: vi.fn(),
  getWebAppAuthSessionSnapshot: () => 0,
  subscribeWebAppAuthSession: () => () => undefined,
}))

vi.mock('@/service/webapp-address', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/webapp-address')>()),
  resolveWebAppAddress: () => webAppAddress,
}))

const resetQueryStates = () => {
  appInfoQueryState.data = {
    app_id: 'app-id',
    custom_config: null,
    site: {
      title: 'Workflow App',
    },
  }
  appInfoQueryState.error = null
  appInfoQueryState.isLoading = false
  appInfoQueryState.isFetching = false

  appParamsQueryState.data = makeParameters()
  appParamsQueryState.error = null
  appParamsQueryState.isLoading = false
  appParamsQueryState.isFetching = false

  appMetaQueryState.data = {
    tool_icons: {},
  }
  appMetaQueryState.error = null
  appMetaQueryState.isLoading = false
  appMetaQueryState.isFetching = false

  userCanAccessAppQueryState.data = {
    result: true,
  }
  userCanAccessAppQueryState.error = null
  userCanAccessAppQueryState.isLoading = false
  userCanAccessAppQueryState.isFetching = false

  accountStatusQueryState.data = { logged_in: false, app_logged_in: true }
  accountStatusQueryState.error = null
  accountStatusQueryState.isLoading = false
  accountStatusQueryState.isFetching = false
}

function WorkflowEntry() {
  const entry = useWebAppEntry()
  return (
    <>
      <input aria-label="Workflow draft" defaultValue="" />
      <button type="button" disabled={!entry?.canRun}>
        Run App
      </button>
      <output aria-label="App entry status">{entry?.status}</output>
      <output aria-label="Account status">
        {entry && 'account' in entry ? entry.account : ''}
      </output>
      <SignIn />
    </>
  )
}

const layout = (
  <AuthenticatedLayout>
    <WorkflowEntry />
  </AuthenticatedLayout>
)
const renderLayout = () => render(layout)

describe('AuthenticatedLayout', () => {
  beforeEach(() => {
    queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    seedSystemFeatures(queryClient, { webapp_auth: { enabled: true } })
    vi.mocked(getWebAppLoginMode).mockReturnValue('console')
    resetQueryStates()
    useWebAppStore.setState({ shareCode: 'share-code' })
  })
  afterEach(() => queryClient.clear())

  it('remembers the published language for a later visit to the same app', () => {
    onTestFinished(() => localStorage.clear())
    appInfoQueryState.data = {
      app_id: 'app-id',
      custom_config: null,
      site: { title: 'Market Scout', default_language: 'ja-JP' },
    }

    renderLayout()

    const { result } = renderHook(() => ({
      current: usePreviousWebAppLanguage(webAppAddress),
      other: usePreviousWebAppLanguage({ kind: 'default', code: 'another-code' }),
      environment: usePreviousWebAppLanguage({ kind: 'environment', code: 'share-code' }),
    }))
    expect(result.current).toEqual({ current: 'ja-JP', other: undefined, environment: undefined })
  })

  describe('Loading State', () => {
    it('should preserve the draft while App, access, and account data refetch in the background', async () => {
      const user = userEvent.setup()
      const { rerender } = renderLayout()
      await user.type(screen.getByRole('textbox', { name: 'Workflow draft' }), 'Unsaved draft')
      appInfoQueryState.isFetching = true
      appParamsQueryState.isFetching = true
      appMetaQueryState.isFetching = true
      userCanAccessAppQueryState.isFetching = true
      accountStatusQueryState.isFetching = true

      rerender(
        <AuthenticatedLayout>
          <WorkflowEntry />
        </AuthenticatedLayout>,
      )
      expect(screen.getByRole('textbox', { name: 'Workflow draft' })).toHaveValue('Unsaved draft')
      expect(screen.getByRole('button', { name: 'Run App' })).toBeEnabled()
    })

    it('should hide children while initial app config is loading', () => {
      appInfoQueryState.data = undefined
      appInfoQueryState.isLoading = true
      appInfoQueryState.isFetching = true

      renderLayout()

      expect(screen.queryByRole('textbox', { name: 'Workflow draft' })).not.toBeInTheDocument()
    })

    it.each([
      { name: 'parameters', query: appParamsQueryState },
      { name: 'permission', query: userCanAccessAppQueryState },
    ])('should withhold children until initial $name is known', ({ query }) => {
      query.data = undefined
      query.isLoading = true
      query.isFetching = true

      renderLayout()

      expect(screen.queryByRole('textbox', { name: 'Workflow draft' })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Run App' })).not.toBeInTheDocument()
    })
  })

  it.each([
    { name: 'App', query: appInfoQueryState },
    { name: 'parameters', query: appParamsQueryState },
    { name: 'permission', query: userCanAccessAppQueryState },
  ])('should show an unavailable page when initial $name lookup fails', ({ name, query }) => {
    query.data = undefined
    query.error = new Error(`${name} lookup failed`)

    renderLayout()

    expect(screen.getByText(`${name} lookup failed`)).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'Workflow draft' })).not.toBeInTheDocument()
  })

  it('should explain a failed connection without the request address', () => {
    appInfoQueryState.data = undefined
    appInfoQueryState.error = Object.assign(new Error('Request failed: GET https://api.dify.ai'), {
      name: 'NetworkError',
    })

    renderLayout()

    expect(screen.getByText('requestErrors.generic.network')).toBeInTheDocument()
    expect(screen.queryByText(/api\.dify\.ai/)).not.toBeInTheDocument()
  })

  it('should allow an anonymous user with an App passport to use a Workspace-only App', () => {
    renderLayout()

    expect(screen.getByRole('status', { name: 'Account status' })).toHaveTextContent('anonymous')
    expect(screen.getByRole('status', { name: 'App entry status' })).toHaveTextContent('ready')
    expect(screen.getByRole('button', { name: 'Run App' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'share.auth.signIn' })).toBeInTheDocument()
  })

  it('expires a cookie-only Account session when login status reports it is no longer authenticated', () => {
    vi.mocked(getWebAppLoginMode).mockReturnValue('end_user')
    accountStatusQueryState.data = { logged_in: false, app_logged_in: false }

    renderLayout()

    expect(expireWebAppAccountSession).toHaveBeenCalledOnce()
  })

  it('should keep a Workspace-only App runnable while optional account status is loading', () => {
    accountStatusQueryState.data = undefined
    accountStatusQueryState.isLoading = true
    accountStatusQueryState.isFetching = true

    renderLayout()

    expect(screen.getByRole('textbox', { name: 'Workflow draft' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Run App' })).toBeEnabled()
    expect(screen.getByRole('status', { name: 'Account status' })).toHaveTextContent('loading')
    expect(screen.queryByRole('button', { name: 'share.auth.signIn' })).not.toBeInTheDocument()
  })

  it('should preserve the draft and allow use when optional account lookup fails', async () => {
    const user = userEvent.setup()
    const { rerender } = renderLayout()
    await user.type(screen.getByRole('textbox', { name: 'Workflow draft' }), 'Unsaved draft')
    accountStatusQueryState.error = new Error('Account lookup failed')

    rerender(
      <AuthenticatedLayout>
        <WorkflowEntry />
      </AuthenticatedLayout>,
    )

    expect(screen.getByRole('textbox', { name: 'Workflow draft' })).toHaveValue('Unsaved draft')
    expect(screen.getByRole('button', { name: 'Run App' })).toBeEnabled()
    expect(screen.getByRole('status', { name: 'Account status' })).toHaveTextContent('unavailable')
    expect(screen.queryByRole('button', { name: 'share.auth.signIn' })).not.toBeInTheDocument()
  })

  it.each([
    { name: 'anonymous', loginStatus: { logged_in: false, app_logged_in: true } },
    { name: 'authenticated', loginStatus: { logged_in: true, app_logged_in: true } },
    { name: 'unknown', loginStatus: undefined },
  ])(
    'should keep required connections pending for an $name account until preflight',
    ({ loginStatus }) => {
      accountStatusQueryState.data = loginStatus
      appParamsQueryState.data = {
        ...makeParameters(),
        requires_end_user_connections: true,
        connection_requirements: [
          {
            provider: 'langgenius/google/google',
            provider_label: 'Google',
            verified: false,
            title: 'Search',
            purpose: 'Search documents',
            node_id: 'search-node',
            icon: '/provider-icon.svg',
            icon_dark: null,
            plugin_unique_identifier: 'langgenius/google:1.0.0@digest',
            node_ids: ['search-node', 'follow-up-node'],
            allowed_credential_types: ['api-key'],
          },
        ],
      }

      renderLayout()

      expect(screen.getByRole('status', { name: 'App entry status' })).toHaveTextContent(
        'connections-pending',
      )
      expect(screen.getByRole('button', { name: 'Run App' })).toBeDisabled()
    },
  )

  it('should check access for the App in the current address and session', () => {
    renderLayout()

    expect(permissionQueryOptions).toHaveBeenLastCalledWith({
      input: { query: { appId: 'app-id' } },
      context: { address: webAppAddress, authSession: 0 },
    })
  })

  it('should let the user in without an access check when Web App auth is disabled', () => {
    seedSystemFeatures(queryClient, { webapp_auth: { enabled: false } })
    userCanAccessAppQueryState.data = undefined
    userCanAccessAppQueryState.isLoading = true

    renderLayout()

    expect(permissionQueryOptions).toHaveBeenLastCalledWith(
      expect.objectContaining({ input: skipToken }),
    )
    expect(screen.getByRole('button', { name: 'Run App' })).toBeEnabled()
  })

  it('should expose the unauthorized logout action as a button', async () => {
    const user = userEvent.setup()
    userCanAccessAppQueryState.data = { result: false }

    renderLayout()

    await user.click(screen.getByRole('button', { name: 'common.userProfile.logout' }))

    expect(webAppLogout).toHaveBeenCalledWith(webAppAddress)
    expect(navigation.router.replace).toHaveBeenCalledWith(
      '/webapp-signin?redirect_url=%2Fworkflow%2Fshare-code',
    )
  })
})
