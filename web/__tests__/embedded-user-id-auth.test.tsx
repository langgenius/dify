import { render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Component as CheckCode } from '@/app/routes/webapp/webapp-signin/check-code.route'
import MailAndCodeAuth from '@/app/routes/webapp/webapp-signin/components/mail-and-code-auth'
import MailAndPasswordAuth from '@/app/routes/webapp/webapp-signin/components/mail-and-password-auth'
import { useWebAppStore } from '@/context/web-app-context'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'

const navigation = createTestNavigation({ url: '/chatbot/test-app' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const webAppLoginMock = vi.fn()
const webAppEmailLoginWithCodeMock = vi.fn()
const sendWebAppEMailLoginCodeMock = vi.fn()

vi.mock('@/service/webapp', () => ({
  webAppClient: {
    login: {
      post: (...args: unknown[]) => webAppLoginMock(...args),
    },
    emailCodeLogin: {
      post: (...args: unknown[]) => sendWebAppEMailLoginCodeMock(...args),
      validity: {
        post: (...args: unknown[]) => webAppEmailLoginWithCodeMock(...args),
      },
    },
  },
}))

const fetchAccessTokenMock = vi.fn()

vi.mock('@/service/share', () => ({
  fetchAccessToken: (...args: unknown[]) => fetchAccessTokenMock(...args),
}))

const setWebAppAccessTokenMock = vi.fn()
const setWebAppPassportMock = vi.fn()

vi.mock('@/service/webapp-auth', () => ({
  setWebAppAccessToken: (...args: unknown[]) => setWebAppAccessTokenMock(...args),
  setWebAppPassport: (...args: unknown[]) => setWebAppPassportMock(...args),
}))

vi.mock('@/app/components/signin/countdown', () => ({
  default: () => <div data-testid="countdown" />,
}))

beforeEach(() => {
  vi.clearAllMocks()
  useWebAppStore.setState({ embeddedUserId: 'embedded-user-99', shareCode: 'test-app' })
})

describe('embedded user id propagation in authentication flows', () => {
  it('passes embedded user id when logging in with email and password', async () => {
    const user = userEvent.setup()
    const params = new URLSearchParams()
    params.set('redirect_url', encodeURIComponent('/chatbot/test-app'))
    navigation.navigate(`?${params}`)

    webAppLoginMock.mockResolvedValue({ result: 'success', data: { access_token: 'login-token' } })
    fetchAccessTokenMock.mockResolvedValue({ access_token: 'passport-token' })

    render(<MailAndPasswordAuth email="" onEmailChange={vi.fn()} isEmailSetup />)

    await user.type(screen.getByLabelText('login.email'), 'user@example.com')
    await user.type(screen.getByLabelText(/login\.password/), 'strong-password')
    await user.click(screen.getByRole('button', { name: 'login.signBtn' }))

    await waitFor(() => {
      expect(fetchAccessTokenMock).toHaveBeenCalledWith({
        appCode: 'test-app',
        userId: 'embedded-user-99',
      })
    })
    expect(setWebAppAccessTokenMock).toHaveBeenCalledWith('login-token')
    expect(setWebAppPassportMock).toHaveBeenCalledWith(
      { kind: 'default', code: 'test-app' },
      'passport-token',
      'authenticated',
    )
    expect(navigation.router.replace).toHaveBeenCalledWith('/chatbot/test-app')
  })

  it('does not call password login services when the redirect target is external', async () => {
    const user = userEvent.setup()
    const params = new URLSearchParams()
    params.set('redirect_url', 'https://evil.example/chatbot/evil-app')
    navigation.navigate(`?${params}`)

    render(<MailAndPasswordAuth email="" onEmailChange={vi.fn()} isEmailSetup />)

    await user.type(screen.getByLabelText('login.email'), 'user@example.com')
    await user.type(screen.getByLabelText(/login\.password/), 'strong-password')
    await user.click(screen.getByRole('button', { name: 'login.signBtn' }))

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(webAppLoginMock).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })

  it('does not request an email code when the redirect target is external', async () => {
    const user = userEvent.setup()
    const params = new URLSearchParams()
    params.set('redirect_url', 'https://evil.example/chatbot/evil-app')
    navigation.navigate(`?${params}`)

    render(<MailAndCodeAuth email="user@example.com" onEmailChange={vi.fn()} />)

    await user.click(screen.getByRole('button', { name: 'login.signup.verifyMail' }))

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(sendWebAppEMailLoginCodeMock).not.toHaveBeenCalled()
  })

  it('passes embedded user id when verifying email code', async () => {
    const user = userEvent.setup()
    const params = new URLSearchParams()
    params.set('redirect_url', encodeURIComponent('/chatbot/test-app'))
    params.set('email', encodeURIComponent('user@example.com'))
    params.set('token', encodeURIComponent('token-abc'))
    navigation.navigate(`?${params}`)

    webAppEmailLoginWithCodeMock.mockResolvedValue({
      result: 'success',
      data: { access_token: 'code-token' },
    })
    fetchAccessTokenMock.mockResolvedValue({ access_token: 'passport-token' })

    render(<CheckCode />)

    await user.type(
      screen.getByPlaceholderText('login.checkCode.verificationCodePlaceholder'),
      '123456',
    )
    await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

    await waitFor(() => {
      expect(fetchAccessTokenMock).toHaveBeenCalledWith({
        appCode: 'test-app',
        userId: 'embedded-user-99',
      })
    })
    expect(setWebAppAccessTokenMock).toHaveBeenCalledWith('code-token')
    expect(setWebAppPassportMock).toHaveBeenCalledWith(
      { kind: 'default', code: 'test-app' },
      'passport-token',
      'authenticated',
    )
    expect(navigation.router.replace).toHaveBeenCalledWith('/chatbot/test-app')
  })

  it('does not call code login services when the redirect target is external', async () => {
    const user = userEvent.setup()
    const params = new URLSearchParams()
    params.set('redirect_url', 'https://evil.example/chatbot/evil-app')
    params.set('email', encodeURIComponent('user@example.com'))
    params.set('token', encodeURIComponent('token-abc'))
    navigation.navigate(`?${params}`)

    render(<CheckCode />)

    await user.type(
      screen.getByPlaceholderText('login.checkCode.verificationCodePlaceholder'),
      '123456',
    )
    await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(webAppEmailLoginWithCodeMock).not.toHaveBeenCalled()
    expect(fetchAccessTokenMock).not.toHaveBeenCalled()
  })
})
