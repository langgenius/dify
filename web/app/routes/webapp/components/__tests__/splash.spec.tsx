import { act, render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useWebAppStore } from '@/context/web-app-context'
import { AccessMode } from '@/models/access-control'
import { createHttpError } from '@/service/http-error'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import Splash from '../splash'

const navigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const webAppAuthMocks = vi.hoisted(() => ({
  setWebAppAccessToken: vi.fn(),
  setWebAppPassport: vi.fn(),
  webAppLoginStatus: vi.fn(),
  webAppLogout: vi.fn(),
  getAuthenticatedWebAppPassport: vi.fn(),
  getWebAppAccessToken: vi.fn(),
  getWebAppLoginMode: vi.fn(),
  expireWebAppAccountSession: vi.fn(),
  captureWebAppAuthSession: () => () => true,
  getWebAppAuthSessionSnapshot: () => 0,
}))

const accountClient = vi.hoisted(() => ({
  login: { status: { get: vi.fn() } },
  passport: { get: vi.fn() },
}))
vi.mock('@/service/webapp', () => ({ webAppClient: accountClient }))

const fetchAccessTokenMock = vi.hoisted(() => vi.fn())
const ipAccessState = vi.hoisted(() => ({
  scope: {},
  isCurrent: true,
  isDenied: false,
  deniedError: new Error('IP access denied'),
}))

const originalUrl = window.location.href
afterEach(() => {
  useWebAppStore.setState(useWebAppStore.getInitialState(), true)
  window.history.replaceState({}, '', originalUrl)
})

vi.mock('@/features/app-access-error/state', () => ({
  captureAppAccessScope: () => ipAccessState.scope,
  hasAppAccessError: () => ipAccessState.isDenied,
  isAppAccessScopeCurrent: () => ipAccessState.isCurrent,
  isAppAccessError: (error: unknown) => error === ipAccessState.deniedError,
}))

vi.mock('@/service/share', () => ({
  fetchAccessToken: (...args: unknown[]) => fetchAccessTokenMock(...args),
}))

vi.mock('@/service/webapp-auth', () => webAppAuthMocks)

describe('Splash', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    useWebAppStore.setState({ shareCode: 'share-app' })
    useWebAppStore.setState({ webAppAccessMode: AccessMode.PUBLIC })
    useWebAppStore.setState({ embeddedUserId: 'embedded-user' })
    webAppAuthMocks.webAppLogout.mockResolvedValue(undefined)
    webAppAuthMocks.getWebAppAccessToken.mockReturnValue('')
    webAppAuthMocks.getWebAppLoginMode.mockReturnValue('console')
    ipAccessState.isCurrent = true
    ipAccessState.isDenied = false
    navigation.navigate('/chatbot/share-app')
    window.history.replaceState({}, '', '/chatbot/share-app')
    navigation.navigate(
      `?${new URLSearchParams({
        redirect_url: 'https://evil.example/chatbot/evil-app',
      })}`,
    )
    webAppAuthMocks.webAppLoginStatus.mockResolvedValue({
      userLoggedIn: false,
      appLoggedIn: false,
    })
  })

  it('keeps the enterprise sign-in route on its original flow even with an App user cookie session', async () => {
    navigation.navigate('/webapp-signin?redirect_url=/workflow/share-app')
    webAppAuthMocks.getWebAppLoginMode.mockReturnValue('end_user')
    render(
      <Splash>
        <div>enterprise sign-in</div>
      </Splash>,
    )
    await screen.findByText('enterprise sign-in')
    expect(webAppAuthMocks.webAppLoginStatus).toHaveBeenCalledWith('share-app', 'embedded-user')
    expect(accountClient.login.status.get).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('restores a cookie-backed account Passport with end_user mode instead of replacing it with an anonymous Passport', async () => {
    navigation.navigate('?')
    webAppAuthMocks.getWebAppLoginMode.mockReturnValue('end_user')
    accountClient.login.status.get.mockResolvedValue({ logged_in: true, app_logged_in: false })
    accountClient.passport.get.mockResolvedValue({ access_token: 'account-passport' })
    render(
      <Splash>
        <div>account App</div>
      </Splash>,
    )
    await screen.findByText('account App')
    expect(accountClient.passport.get).toHaveBeenCalledWith(
      { query: { mode: 'end_user' } },
      expect.objectContaining({
        context: expect.objectContaining({ address: { kind: 'default', code: 'share-app' } }),
      }),
    )
    expect(webAppAuthMocks.setWebAppPassport).toHaveBeenCalledWith(
      { kind: 'default', code: 'share-app' },
      'account-passport',
      'authenticated',
      'end_user',
    )
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('clears an expired cookie session before anonymous initialization can resume', async () => {
    navigation.navigate('?')
    webAppAuthMocks.getWebAppLoginMode.mockReturnValue('end_user')
    accountClient.login.status.get.mockResolvedValue({ logged_in: false, app_logged_in: false })
    render(
      <Splash>
        <div>App content</div>
      </Splash>,
    )
    await waitFor(() => expect(webAppAuthMocks.expireWebAppAccountSession).toHaveBeenCalledOnce())
    expect(screen.queryByText('App content')).not.toBeInTheDocument()
    expect(accountClient.passport.get).not.toHaveBeenCalled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('recovers an account that expires between the login check and Passport renewal without forcing sign-in', async () => {
    navigation.navigate('?')
    webAppAuthMocks.getWebAppLoginMode.mockReturnValue('end_user')
    accountClient.login.status.get.mockResolvedValue({ logged_in: true, app_logged_in: false })
    accountClient.passport.get.mockRejectedValue(
      createHttpError(new Response(null, { status: 401 })),
    )
    render(
      <Splash>
        <div>App content</div>
      </Splash>,
    )
    await waitFor(() => expect(webAppAuthMocks.expireWebAppAccountSession).toHaveBeenCalledOnce())
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('keeps environment Apps on their existing authentication flow even when an ordinary App cookie session is active', async () => {
    navigation.navigate('/environment/workflow/environment-app')
    window.history.replaceState({}, '', '/environment/workflow/environment-app')
    useWebAppStore.setState({ shareCode: 'environment-app' })
    webAppAuthMocks.getWebAppLoginMode.mockReturnValue('end_user')
    webAppAuthMocks.webAppLoginStatus.mockResolvedValue({ userLoggedIn: true, appLoggedIn: true })
    render(
      <Splash>
        <div>environment App</div>
      </Splash>,
    )
    await screen.findByText('environment App')
    expect(webAppAuthMocks.webAppLoginStatus).toHaveBeenCalledWith(
      'environment-app',
      'embedded-user',
    )
    expect(accountClient.login.status.get).not.toHaveBeenCalled()
  })

  it('uses the enterprise sign-in flow for an external App while another App uses an account', async () => {
    navigation.navigate('?')
    useWebAppStore.setState({ webAppAccessMode: AccessMode.EXTERNAL_MEMBERS })
    webAppAuthMocks.getWebAppLoginMode.mockImplementation((address) =>
      address ? 'console' : 'end_user',
    )
    webAppAuthMocks.webAppLoginStatus.mockResolvedValue({ userLoggedIn: true, appLoggedIn: true })
    render(
      <Splash>
        <div>Enterprise App</div>
      </Splash>,
    )

    await screen.findByText('Enterprise App')
    expect(webAppAuthMocks.webAppLoginStatus).toHaveBeenCalledWith('share-app', 'embedded-user')
    expect(accountClient.login.status.get).not.toHaveBeenCalled()
  })

  it('should use the login fallback without checking auth when the redirect target is external', async () => {
    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(webAppAuthMocks.webAppLoginStatus).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('should use the login fallback without checking auth when redirect_url is empty', async () => {
    navigation.navigate('?redirect_url=')

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(webAppAuthMocks.webAppLoginStatus).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('should use the fallback without checking auth when the sign-in page has no target', async () => {
    navigation.navigate('/webapp-signin')
    useWebAppStore.setState({ shareCode: null })

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(webAppAuthMocks.webAppLoginStatus).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('should fall back before checking auth when a nested sign-in route has stale share state', async () => {
    navigation.navigate('/webapp-signin/check-code')
    useWebAppStore.setState({ shareCode: 'previous-share-app' })

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(webAppAuthMocks.webAppLoginStatus).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('should show the app unavailable state when a public Web App passport is not found', async () => {
    navigation.navigate('?')
    webAppAuthMocks.webAppLoginStatus.mockResolvedValue({
      userLoggedIn: true,
      appLoggedIn: false,
    })
    fetchAccessTokenMock.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    expect(await screen.findByText('share.common.appUnavailable')).toBeInTheDocument()
  })

  it('should redirect an unauthenticated sso verified environment to the sign-in page', async () => {
    navigation.navigate('/environment/chat/environment-app')
    window.history.replaceState({}, '', '/environment/chat/environment-app')
    useWebAppStore.setState({ shareCode: 'environment-app' })
    useWebAppStore.setState({ webAppAccessMode: AccessMode.EXTERNAL_MEMBERS })

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith(
        '/webapp-signin?redirect_url=%2Fenvironment%2Fchat%2Fenvironment-app',
      )
    })
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
    expect(screen.queryByText('share application')).not.toBeInTheDocument()
  })

  it('should redirect an sso verified environment when its passport cannot be issued', async () => {
    navigation.navigate(
      '/environment/chat/environment-app?query=keep-me&web_sso_token=expired-token',
    )
    window.history.replaceState({}, '', '/environment/chat/environment-app')
    useWebAppStore.setState({ shareCode: 'environment-app' })
    useWebAppStore.setState({ webAppAccessMode: AccessMode.EXTERNAL_MEMBERS })
    webAppAuthMocks.webAppLoginStatus.mockResolvedValue({
      userLoggedIn: true,
      appLoggedIn: false,
    })
    fetchAccessTokenMock.mockRejectedValue(createHttpError(new Response(null, { status: 401 })))

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith(
        '/webapp-signin?redirect_url=%2Fenvironment%2Fchat%2Fenvironment-app%3Fquery%3Dkeep-me',
      )
    })
    expect(webAppAuthMocks.webAppLogout).toHaveBeenCalledWith({
      kind: 'environment',
      code: 'environment-app',
    })
    expect(screen.queryByText('share application')).not.toBeInTheDocument()
  })

  it('should keep the existing authentication surface for an ordinary Web App', async () => {
    navigation.navigate('?')

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    expect(await screen.findByText('share application')).toBeInTheDocument()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('logs out and returns from the unavailable state through its keyboard action', async () => {
    const user = userEvent.setup()
    navigation.navigate(
      `?${new URLSearchParams({
        code: '404',
        message: 'The Web App is unavailable.',
      })}`,
    )

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    screen.getByRole('button', { name: 'share.login.backToHome' }).focus()
    await user.keyboard('{Enter}')
    expect(webAppAuthMocks.webAppLogout).toHaveBeenCalledWith({
      kind: 'default',
      code: 'share-app',
    })
    expect(navigation.router.replace).toHaveBeenCalledWith('/webapp-signin')
  })

  it.each(['login status', 'passport'])(
    'should stop initialization when %s is denied by IP policy',
    async (request) => {
      navigation.navigate('?')
      if (request === 'login status') {
        webAppAuthMocks.webAppLoginStatus.mockRejectedValue(ipAccessState.deniedError)
      } else {
        webAppAuthMocks.webAppLoginStatus.mockResolvedValue({
          userLoggedIn: true,
          appLoggedIn: false,
        })
        fetchAccessTokenMock.mockRejectedValue(ipAccessState.deniedError)
      }

      await act(async () => {
        render(
          <Splash>
            <div>share application</div>
          </Splash>,
        )
      })

      expect(webAppAuthMocks.webAppLoginStatus).toHaveBeenCalledTimes(1)
      expect(webAppAuthMocks.webAppLogout).not.toHaveBeenCalled()
      expect(webAppAuthMocks.setWebAppPassport).not.toHaveBeenCalled()
      expect(navigation.router.replace).not.toHaveBeenCalled()
      expect(screen.queryByText('share application')).not.toBeInTheDocument()
      expect(screen.queryByText('share.common.appUnavailable')).not.toBeInTheDocument()
    },
  )

  it('should show an unavailable state when login status fails without allowing the app to load', async () => {
    navigation.navigate('?')
    webAppAuthMocks.webAppLoginStatus.mockRejectedValue(
      createHttpError(new Response(null, { status: 503 })),
    )

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    expect(await screen.findByText('share.common.appUnknownError')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '503' })).toBeInTheDocument()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
    expect(webAppAuthMocks.webAppLogout).not.toHaveBeenCalled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(screen.queryByText('share application')).not.toBeInTheDocument()
  })

  it('should show the server message when login status fails with an HTTP error', async () => {
    navigation.navigate('?')
    webAppAuthMocks.webAppLoginStatus.mockRejectedValue(
      createHttpError(new Response(null, { status: 503 }), {
        message: 'Web App is under maintenance',
      }),
    )

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    expect(await screen.findByText('Web App is under maintenance')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '503' })).toBeInTheDocument()
    expect(screen.queryByText('share.common.appUnknownError')).not.toBeInTheDocument()
  })

  it('should explain a failed connection when login status fails without a response', async () => {
    navigation.navigate('?')
    webAppAuthMocks.webAppLoginStatus.mockRejectedValue(new TypeError('Failed to fetch'))

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    expect(await screen.findByText('requestErrors.generic.network')).toBeInTheDocument()
    expect(screen.queryByText('Failed to fetch')).not.toBeInTheDocument()
  })

  it('should keep authentication and block initialization when the passport policy service is unavailable', async () => {
    navigation.navigate('?')
    webAppAuthMocks.webAppLoginStatus.mockResolvedValue({
      userLoggedIn: true,
      appLoggedIn: false,
    })
    fetchAccessTokenMock.mockRejectedValue(
      createHttpError(new Response(null, { status: 503 }), { code: 'policy_unavailable' }),
    )

    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )

    expect(await screen.findByText('share.common.appUnknownError')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '503' })).toBeInTheDocument()
    expect(webAppAuthMocks.webAppLogout).not.toHaveBeenCalled()
    expect(webAppAuthMocks.setWebAppPassport).not.toHaveBeenCalled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(screen.queryByText('share application')).not.toBeInTheDocument()
  })

  it.each(['IP denial', 'navigation', 'unmount'])(
    'should ignore login status received after %s',
    async (interruption) => {
      navigation.navigate('?')
      let finishLogin!: (value: { userLoggedIn: boolean; appLoggedIn: boolean }) => void
      webAppAuthMocks.webAppLoginStatus.mockReturnValue(
        new Promise((resolve) => {
          finishLogin = resolve
        }),
      )
      const { unmount } = render(
        <Splash>
          <div>share application</div>
        </Splash>,
      )

      if (interruption === 'IP denial') ipAccessState.isDenied = true
      else if (interruption === 'navigation') ipAccessState.isCurrent = false
      else unmount()

      await act(async () => {
        finishLogin({ userLoggedIn: true, appLoggedIn: false })
      })

      expect(fetchAccessTokenMock).not.toHaveBeenCalled()
      expect(webAppAuthMocks.webAppLogout).not.toHaveBeenCalled()
      expect(navigation.router.replace).not.toHaveBeenCalled()
      expect(screen.queryByText('share application')).not.toBeInTheDocument()
    },
  )

  it.each(['IP denial', 'navigation', 'unmount'])(
    'should ignore a passport received after %s',
    async (interruption) => {
      navigation.navigate('?')
      webAppAuthMocks.webAppLoginStatus.mockResolvedValue({
        userLoggedIn: true,
        appLoggedIn: false,
      })
      let finishPassport!: (value: { access_token: string }) => void
      fetchAccessTokenMock.mockReturnValue(
        new Promise((resolve) => {
          finishPassport = resolve
        }),
      )
      const { unmount } = render(
        <Splash>
          <div>share application</div>
        </Splash>,
      )
      await waitFor(() => expect(fetchAccessTokenMock).toHaveBeenCalledTimes(1))

      if (interruption === 'IP denial') ipAccessState.isDenied = true
      else if (interruption === 'navigation') ipAccessState.isCurrent = false
      else unmount()

      await act(async () => {
        finishPassport({ access_token: 'late-passport' })
      })

      expect(webAppAuthMocks.setWebAppPassport).not.toHaveBeenCalled()
      expect(webAppAuthMocks.webAppLogout).not.toHaveBeenCalled()
      expect(navigation.router.replace).not.toHaveBeenCalled()
      expect(screen.queryByText('share application')).not.toBeInTheDocument()
    },
  )

  it('should not sign out after a pending passport fails following IP denial', async () => {
    navigation.navigate('?')
    webAppAuthMocks.webAppLoginStatus.mockResolvedValue({
      userLoggedIn: true,
      appLoggedIn: false,
    })
    let rejectPassport!: (error: Response) => void
    fetchAccessTokenMock.mockReturnValue(
      new Promise((_resolve, reject) => {
        rejectPassport = reject
      }),
    )
    render(
      <Splash>
        <div>share application</div>
      </Splash>,
    )
    await waitFor(() => expect(fetchAccessTokenMock).toHaveBeenCalledTimes(1))

    ipAccessState.isDenied = true
    await act(async () => {
      rejectPassport(new Response(null, { status: 401 }))
    })

    expect(webAppAuthMocks.webAppLogout).not.toHaveBeenCalled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
    expect(screen.queryByText('share application')).not.toBeInTheDocument()
  })
})
