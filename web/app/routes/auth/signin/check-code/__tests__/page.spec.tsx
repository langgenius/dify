import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { ComponentProps } from 'react'
import type { TurnstileApi, TurnstileRenderOptions } from '../../components/turnstile'
import type { Script } from '@/app/components/base/script'
import { noop, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  COUNT_DOWN_TIME_MS,
  verificationCodeResendAtStorage,
} from '@/app/components/signin/storage'
import { toast } from '@/app/notifications'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleClient } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { seedSystemFeatures } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { Component as CheckCode } from '../check-code.route'

const navigation = createTestNavigation({ url: '/signin/check-code' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const serviceBaseMocks = vi.hoisted(() => ({
  request: vi.fn(),
}))

type ScriptProps = ComponentProps<typeof Script>

const turnstileMocks = vi.hoisted(() => ({
  deploymentEdition: 'COMMUNITY' as DeploymentEdition,
  remove: vi.fn<TurnstileApi['remove']>(),
  render: vi.fn<TurnstileApi['render']>(),
  reset: vi.fn<TurnstileApi['reset']>(),
  scriptProps: undefined as ScriptProps | undefined,
  siteKey: '',
}))
const turnstileWidgets = new Map<string, HTMLElement>()
let turnstileTokenVersion = 0

vi.mock('@/app/components/base/amplitude/utils', () => ({
  trackEvent: vi.fn(),
}))

vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  get TURNSTILE_SITE_KEY() {
    return turnstileMocks.siteKey
  },
}))

vi.mock('@/app/components/base/script', () => ({
  Script: (props: ScriptProps) => {
    turnstileMocks.scriptProps = props
    return null
  },
}))

vi.mock('@/service/base', () => serviceBaseMocks)

vi.mock('@/service/console', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  const responses = {
    'emailCodeLogin.validity.post': vi.fn(),
    'emailCodeLogin.post': vi.fn(),
  }
  return {
    ...original,
    consoleClient: withConsoleClientResponses(original.consoleClient, responses),
    consoleQuery: withConsoleResponses(original.consoleQuery, responses),
  }
})

vi.mock('@/utils/browser-timezone', () => ({
  getBrowserTimezone: () => 'Asia/Singapore',
}))

function createQueryClient() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  })
  seedSystemFeatures(queryClient, {
    deployment_edition: turnstileMocks.deploymentEdition,
  })
  return queryClient
}

function createDeferred<T>() {
  let resolve: (value: T) => void = () => {}
  const promise = new Promise<T>((resolvePromise) => {
    resolve = resolvePromise
  })
  return { promise, resolve }
}

function installTurnstileApi() {
  Object.defineProperty(window, 'turnstile', {
    configurable: true,
    value: {
      remove: turnstileMocks.remove,
      render: turnstileMocks.render,
      reset: turnstileMocks.reset,
    },
  })
}

const accountProfile: GetAccountProfileResponse = {
  avatar: null,
  avatar_url: null,
  created_at: 1_700_000_000,
  email: 'user@example.com',
  id: 'account-id',
  interface_language: 'en-US',
  interface_theme: 'light',
  is_password_set: true,
  last_login_at: 1_700_000_000,
  last_login_ip: '127.0.0.1',
  name: 'User',
  timezone: 'Asia/Singapore',
}

describe('CheckCode', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    verificationCodeResendAtStorage.reset()
    serviceBaseMocks.request.mockReset()
    vi.mocked(consoleClient.emailCodeLogin.validity.post)
      .mockReset()
      .mockResolvedValue({ result: 'success' })
    vi.mocked(consoleClient.emailCodeLogin.post).mockReset()
    turnstileWidgets.clear()
    turnstileTokenVersion = 0
    navigation.navigate(
      `?${new URLSearchParams({
        email: 'user@example.com',
        redirect_url: '/apps',
        token: 'email-login-token',
      })}`,
    )
    turnstileMocks.deploymentEdition = 'COMMUNITY'
    turnstileMocks.scriptProps = undefined
    turnstileMocks.siteKey = ''
    turnstileMocks.render.mockImplementation(
      (container: HTMLElement, options: TurnstileRenderOptions) => {
        const widgetId = `widget-${turnstileMocks.render.mock.calls.length}`
        turnstileTokenVersion += 1
        const verifyButton = document.createElement('button')
        verifyButton.type = 'button'
        verifyButton.dataset.widgetId = widgetId
        verifyButton.textContent = `verify-turnstile-${options.action}`
        verifyButton.addEventListener('click', () =>
          options.callback(`${options.action}-token-${turnstileTokenVersion}`),
        )
        container.appendChild(verifyButton)
        turnstileWidgets.set(widgetId, verifyButton)
        return widgetId
      },
    )
    turnstileMocks.reset.mockImplementation(() => {
      turnstileTokenVersion += 1
    })
    turnstileMocks.remove.mockImplementation((widgetId: string) => {
      turnstileWidgets.get(widgetId)?.remove()
      turnstileWidgets.delete(widgetId)
    })
    installTurnstileApi()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    verificationCodeResendAtStorage.reset()
  })

  it('associates one localized error with an incomplete verification code', async () => {
    const user = userEvent.setup()
    const queryClient = createQueryClient()
    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    const codeInput = screen.getByLabelText('login.checkCode.verificationCode')
    await user.type(codeInput, '12345{Enter}')

    const errors = await screen.findAllByText('login.checkCode.invalidCode')
    expect(errors).toHaveLength(1)
    expect(codeInput).toHaveAttribute('aria-invalid', 'true')
    expect(codeInput).toHaveAccessibleDescription('login.checkCode.invalidCode')
    expect(codeInput).toHaveFocus()
    expect(consoleClient.emailCodeLogin.validity.post).not.toHaveBeenCalled()
  })

  it('keeps Community verification independent of Turnstile', async () => {
    const user = userEvent.setup()
    const queryClient = createQueryClient()
    vi.mocked(consoleClient.emailCodeLogin.validity.post).mockResolvedValue({ result: 'fail' })
    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
    await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

    expect(consoleClient.emailCodeLogin.validity.post).toHaveBeenCalledWith({
      body: {
        code: 'MTIzNDU2',
        email: 'user@example.com',
        language: expect.any(String),
        timezone: 'Asia/Singapore',
        token: 'email-login-token',
      },
    })
    expect(turnstileMocks.render).not.toHaveBeenCalled()
  })

  it('carries the invitation token so sign-in can join the inviting workspace', async () => {
    const user = userEvent.setup()
    navigation.navigate(`${navigation.url()}&invite_token=invite-token`)
    vi.mocked(consoleClient.emailCodeLogin.validity.post).mockResolvedValue({ result: 'fail' })
    render(
      <QueryClientProvider client={createQueryClient()}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
    await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

    expect(consoleClient.emailCodeLogin.validity.post).toHaveBeenCalledWith({
      body: expect.objectContaining({ invite_token: 'invite-token' }),
    })
  })

  it('does not resend while verification is in progress', async () => {
    const user = userEvent.setup()
    const queryClient = createQueryClient()
    const verificationRequest =
      createDeferred<Awaited<ReturnType<typeof consoleClient.emailCodeLogin.validity.post>>>()
    vi.mocked(consoleClient.emailCodeLogin.validity.post).mockReturnValue(
      verificationRequest.promise,
    )
    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
    await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))
    await waitFor(() => {
      expect(consoleClient.emailCodeLogin.validity.post).toHaveBeenCalledOnce()
    })

    const resendButton = screen.getByRole('button', { name: 'login.checkCode.resend' })
    expect(resendButton).toBeDisabled()
    await user.click(resendButton)
    expect(consoleClient.emailCodeLogin.post).not.toHaveBeenCalled()

    act(() => {
      verificationRequest.resolve({ result: 'fail' })
    })
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'login.checkCode.verify' })).toBeEnabled()
    })
  })

  it('does not verify while resend is in progress', async () => {
    const user = userEvent.setup()
    const queryClient = createQueryClient()
    const resendRequest =
      createDeferred<Awaited<ReturnType<typeof consoleClient.emailCodeLogin.post>>>()
    vi.mocked(consoleClient.emailCodeLogin.post).mockReturnValue(resendRequest.promise)
    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))
    await waitFor(() => {
      expect(consoleClient.emailCodeLogin.post).toHaveBeenCalledOnce()
    })

    const verifyButton = screen.getByRole('button', { name: 'login.checkCode.verify' })
    expect(verifyButton).toBeDisabled()
    await user.click(verifyButton)
    await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '{Enter}')
    expect(consoleClient.emailCodeLogin.validity.post).not.toHaveBeenCalled()

    act(() => {
      resendRequest.resolve({ data: '', result: 'fail' })
    })
    await waitFor(() => {
      expect(verifyButton).toBeEnabled()
    })
    expect(verificationCodeResendAtStorage.get()).toBeNull()
    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
  })

  it('requires a fresh verify-action Turnstile token after every Cloud login attempt', async () => {
    const user = userEvent.setup()
    turnstileMocks.deploymentEdition = 'CLOUD'
    turnstileMocks.siteKey = 'cloud-site-key'
    const queryClient = createQueryClient()
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.mocked(consoleClient.emailCodeLogin.validity.post)
      .mockRejectedValueOnce(new Error('invalid verification code'))
      .mockResolvedValueOnce({ result: 'fail' })

    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    const codeInput = screen.getByLabelText('login.checkCode.verificationCode')
    const verifyButton = screen.getByRole('button', { name: 'login.checkCode.verify' })
    expect(verifyButton).toBeDisabled()

    act(() => {
      turnstileMocks.scriptProps?.onReady?.()
    })
    expect(turnstileMocks.render).toHaveBeenLastCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({ action: 'signin_code_verify' }),
    )
    await user.click(
      await screen.findByRole('button', { name: 'verify-turnstile-signin_code_verify' }),
    )
    expect(verifyButton).toBeEnabled()

    await user.type(codeInput, '123456')
    await user.click(verifyButton)

    await waitFor(() => {
      expect(consoleClient.emailCodeLogin.validity.post).toHaveBeenCalledWith({
        body: expect.objectContaining({
          turnstile_token: 'signin_code_verify-token-1',
        }),
      })
    })
    expect(codeInput).toHaveValue('123456')
    await waitFor(() => {
      expect(verifyButton).toBeDisabled()
      expect(turnstileMocks.reset).toHaveBeenCalledWith('widget-1')
      expect(turnstileMocks.remove).not.toHaveBeenCalled()
      expect(turnstileMocks.render).toHaveBeenCalledTimes(1)
    })
    expect(turnstileMocks.render).toHaveBeenLastCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({ action: 'signin_code_verify' }),
    )
    await user.click(
      await screen.findByRole('button', { name: 'verify-turnstile-signin_code_verify' }),
    )
    await user.click(verifyButton)

    await waitFor(() => {
      expect(consoleClient.emailCodeLogin.validity.post).toHaveBeenLastCalledWith({
        body: expect.objectContaining({
          turnstile_token: 'signin_code_verify-token-2',
        }),
      })
    })
    expect(codeInput).toHaveValue('123456')
  })

  it('keeps the Cloud resend challenge separate from the verify challenge', async () => {
    const user = userEvent.setup()
    turnstileMocks.deploymentEdition = 'CLOUD'
    turnstileMocks.siteKey = 'cloud-site-key'
    const queryClient = createQueryClient()
    vi.mocked(consoleClient.emailCodeLogin.post).mockResolvedValue({
      result: 'success',
      data: 'new-login-token',
    })

    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    const resendButton = screen.getByRole('button', { name: 'login.checkCode.resend' })
    expect(resendButton).toBeEnabled()
    act(() => {
      turnstileMocks.scriptProps?.onReady?.()
    })
    await user.click(
      await screen.findByRole('button', { name: 'verify-turnstile-signin_code_verify' }),
    )
    expect(screen.getByRole('button', { name: 'login.checkCode.verify' })).toBeEnabled()

    await user.click(resendButton)

    expect(resendButton).toBeDisabled()
    expect(screen.getByRole('button', { name: 'login.checkCode.verify' })).toBeDisabled()
    expect(turnstileMocks.remove).toHaveBeenCalledWith('widget-1')
    expect(
      screen.queryByRole('button', { name: 'verify-turnstile-signin_code_verify' }),
    ).not.toBeInTheDocument()
    expect(turnstileMocks.render).toHaveBeenLastCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({ action: 'signin_code' }),
    )
    await user.click(await screen.findByRole('button', { name: 'verify-turnstile-signin_code' }))

    await waitFor(() => {
      expect(consoleClient.emailCodeLogin.post).toHaveBeenCalledWith({
        body: {
          email: 'user@example.com',
          language: expect.any(String),
          turnstile_token: 'signin_code-token-2',
        },
      })
    })
    await waitFor(() => {
      expect(
        screen.queryByRole('button', { name: 'verify-turnstile-signin_code' }),
      ).not.toBeInTheDocument()
    })
    expect(turnstileMocks.render).toHaveBeenLastCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({ action: 'signin_code_verify' }),
    )
  })

  it('keeps Turnstile script-error recovery available during a Cloud resend', async () => {
    const user = userEvent.setup()
    turnstileMocks.deploymentEdition = 'CLOUD'
    turnstileMocks.siteKey = 'cloud-site-key'
    const queryClient = createQueryClient()
    vi.mocked(consoleClient.emailCodeLogin.post).mockResolvedValue({
      result: 'success',
      data: 'new-login-token',
    })
    Object.defineProperty(window, 'turnstile', {
      configurable: true,
      value: undefined,
    })

    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    const resendButton = screen.getByRole('button', { name: 'login.checkCode.resend' })
    await user.click(resendButton)
    const initialScriptSrc = turnstileMocks.scriptProps?.src

    act(() => {
      turnstileMocks.scriptProps?.onError?.(new Event('error'))
    })

    expect(screen.getByRole('alert')).toHaveTextContent('login.turnstile.loadError')
    expect(resendButton).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(turnstileMocks.scriptProps?.src).not.toBe(initialScriptSrc)

    installTurnstileApi()
    act(() => {
      turnstileMocks.scriptProps?.onReady?.()
    })
    await user.click(await screen.findByRole('button', { name: 'verify-turnstile-signin_code' }))

    await waitFor(() => {
      expect(consoleClient.emailCodeLogin.post).toHaveBeenCalledWith({
        body: {
          email: 'user@example.com',
          language: expect.any(String),
          turnstile_token: 'signin_code-token-1',
        },
      })
    })
  })

  it('ignores duplicate resend Turnstile verifications while a Cloud resend request is in flight', async () => {
    const user = userEvent.setup()
    turnstileMocks.deploymentEdition = 'CLOUD'
    turnstileMocks.siteKey = 'cloud-site-key'
    const queryClient = createQueryClient()
    const resendRequest =
      createDeferred<Awaited<ReturnType<typeof consoleClient.emailCodeLogin.post>>>()
    vi.mocked(consoleClient.emailCodeLogin.post).mockReturnValue(resendRequest.promise)

    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))
    const resendTurnstileButton = await screen.findByRole('button', {
      name: 'verify-turnstile-signin_code',
    })
    await user.click(resendTurnstileButton)
    await user.click(resendTurnstileButton)

    expect(consoleClient.emailCodeLogin.post).toHaveBeenCalledTimes(1)

    act(() => {
      resendRequest.resolve({ result: 'success', data: 'new-login-token' })
    })
    await waitFor(() => {
      expect(
        screen.queryByRole('button', { name: 'verify-turnstile-signin_code' }),
      ).not.toBeInTheDocument()
    })
  })

  it('does not require Turnstile outside Cloud based on the site key alone', async () => {
    const user = userEvent.setup()
    const queryClient = createQueryClient()
    turnstileMocks.siteKey = 'site-key-not-used-outside-cloud'
    vi.mocked(consoleClient.emailCodeLogin.post).mockResolvedValue({
      result: 'success',
      data: 'new-login-token',
    })

    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    expect(screen.queryByRole('button', { name: /verify-turnstile-/ })).not.toBeInTheDocument()
    const resendButton = screen.getByRole('button', { name: 'login.checkCode.resend' })
    expect(resendButton).toBeEnabled()
    const before = Date.now()
    await user.click(resendButton)

    expect(consoleClient.emailCodeLogin.post).toHaveBeenCalledWith({
      body: { email: 'user@example.com', language: expect.any(String) },
    })
    await waitFor(() =>
      expect(
        screen.queryByRole('button', { name: 'login.checkCode.resend' }),
      ).not.toBeInTheDocument(),
    )
    const after = Date.now()
    const resendAt = verificationCodeResendAtStorage.get()
    expect(resendAt).not.toBeNull()
    expect(resendAt!).toBeGreaterThanOrEqual(before + COUNT_DOWN_TIME_MS)
    expect(resendAt!).toBeLessThanOrEqual(after + COUNT_DOWN_TIME_MS)
    const redirect = new URL(navigation.router.replace.mock.calls[0]![0], 'http://localhost')
    expect(redirect.pathname).toBe('/signin/check-code')
    expect(redirect.searchParams.get('token')).toBe('new-login-token')
  })

  it('reports a verification request that fails before the server responds', async () => {
    const user = userEvent.setup()
    const toastError = vi.spyOn(toast, 'error').mockReturnValue('toast-id')
    const queryClient = createQueryClient()
    vi.mocked(consoleClient.emailCodeLogin.validity.post).mockRejectedValue(
      new TypeError('Failed to fetch'),
    )
    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
    await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

    await waitFor(() => {
      expect(toastError).toHaveBeenCalledWith('login.error.unknown')
    })
    expect(screen.getByRole('button', { name: 'login.checkCode.verify' })).toBeEnabled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  it('leaves server verification errors to the request error toast', async () => {
    const user = userEvent.setup()
    const toastError = vi.spyOn(toast, 'error').mockReturnValue('toast-id')
    const queryClient = createQueryClient()
    vi.mocked(consoleClient.emailCodeLogin.validity.post).mockRejectedValue(
      createHttpError(new Response(null, { status: 400 }), {
        code: 'email_code_error',
        message: 'Invalid code',
      }),
    )
    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
    await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'login.checkCode.verify' })).toBeEnabled()
    })
    expect(toastError).not.toHaveBeenCalled()
  })

  it('reports a resend request that fails before the server responds', async () => {
    const user = userEvent.setup()
    const toastError = vi.spyOn(toast, 'error').mockReturnValue('toast-id')
    const queryClient = createQueryClient()
    vi.mocked(consoleClient.emailCodeLogin.post).mockRejectedValue(new TypeError('Failed to fetch'))
    render(
      <QueryClientProvider client={queryClient}>
        <CheckCode />
      </QueryClientProvider>,
    )

    await user.click(screen.getByRole('button', { name: 'login.checkCode.resend' }))

    await waitFor(() => {
      expect(toastError).toHaveBeenCalledWith('login.error.unknown')
    })
    expect(screen.getByRole('button', { name: 'login.checkCode.resend' })).toBeEnabled()
    expect(navigation.router.replace).not.toHaveBeenCalled()
  })

  describe('Post-login profile bootstrap', () => {
    it('returns to Account sign-in with PKCE context after End User verification without requiring a workspace profile', async () => {
      const user = userEvent.setup()
      const replace = vi.fn()
      vi.stubGlobal('location', {
        href: window.location.href,
        origin: window.location.origin,
        pathname: window.location.pathname,
        search: window.location.search,
        hash: window.location.hash,
        replace,
      })
      const target = {
        is_end_user: '1',
        app_code: 'my-webapp',
        code_challenge: 'a'.repeat(43),
        code_challenge_method: 'S256',
        redirect_url:
          'https://agent-app.dify.dev/web-prefix/chat/my-webapp?conversation=current#history',
      }
      navigation.navigate(
        `?${new URLSearchParams({
          ...target,
          email: 'account@example.com',
          token: 'email-login-token',
          invite_token: 'unrelated-invite',
        })}`,
      )
      const queryClient = createQueryClient()
      render(
        <QueryClientProvider client={queryClient}>
          <CheckCode />
        </QueryClientProvider>,
      )

      await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
      await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

      await waitFor(() => expect(replace).toHaveBeenCalledOnce())
      expect(consoleClient.emailCodeLogin.validity.post).toHaveBeenCalledWith({
        body: {
          mode: 'end_user',
          email: 'account@example.com',
          code: 'MTIzNDU2',
          token: 'email-login-token',
          language: expect.any(String),
          timezone: 'Asia/Singapore',
        },
      })
      expect(serviceBaseMocks.request).not.toHaveBeenCalled()
      const resume = new URL(replace.mock.calls[0]![0])
      expect(resume.origin).toBe(window.location.origin)
      expect(resume.pathname).toBe('/signin')
      expect(Object.fromEntries(resume.searchParams)).toEqual(target)
      expect(navigation.router.replace).not.toHaveBeenCalled()
    })

    it('should resolve an inactive profile query before navigating to the console home', async () => {
      const user = userEvent.setup()
      const queryClient = createQueryClient()
      const profileQueryOptions = userProfileQueryOptions()
      const profileQueryKey = profileQueryOptions.queryKey
      let resolveProfileResponse: (response: Response) => void = () => {}
      const profileResponse = new Promise<Response>((resolve) => {
        resolveProfileResponse = resolve
      })
      serviceBaseMocks.request
        .mockRejectedValueOnce(createHttpError(new Response(null, { status: 401 })))
        .mockReturnValueOnce(profileResponse)
      await queryClient.query(profileQueryOptions).catch(noop)
      expect(queryClient.getQueryState(profileQueryKey)?.status).toBe('error')

      render(
        <QueryClientProvider client={queryClient}>
          <CheckCode />
        </QueryClientProvider>,
      )

      await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
      await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

      await waitFor(() => {
        expect(serviceBaseMocks.request).toHaveBeenCalledTimes(2)
      })
      expect(queryClient.getQueryState(profileQueryKey)).toMatchObject({
        fetchStatus: 'fetching',
        status: 'pending',
      })
      expect(navigation.router.replace).not.toHaveBeenCalled()

      resolveProfileResponse(
        new Response(JSON.stringify(accountProfile), {
          headers: {
            'content-type': 'application/json',
            'x-env': 'DEVELOPMENT',
            'x-version': '1.0.0',
          },
          status: 200,
        }),
      )

      await waitFor(() => {
        expect(navigation.router.replace).toHaveBeenCalledWith('/apps')
      })
      expect(queryClient.getQueryState(profileQueryKey)?.status).toBe('success')
    })

    it('should keep a Cloud verification-code login on the current deployment', async () => {
      const user = userEvent.setup()
      const queryClient = createQueryClient()
      const locationReplace = vi.fn()
      navigation.navigate(
        `?${new URLSearchParams({
          email: 'hanxujiang%2B4%40dify.ai',
          token: 'email-login-token',
        })}`,
      )
      serviceBaseMocks.request.mockResolvedValue(
        new Response(JSON.stringify(accountProfile), {
          headers: {
            'content-type': 'application/json',
            'x-env': 'DEVELOPMENT',
            'x-version': '1.0.0',
          },
          status: 200,
        }),
      )
      vi.stubGlobal('location', {
        href: window.location.href,
        pathname: window.location.pathname,
        search: window.location.search,
        hash: window.location.hash,
        origin: 'https://saas.dify.dev',
        replace: locationReplace,
      })

      render(
        <QueryClientProvider client={queryClient}>
          <CheckCode />
        </QueryClientProvider>,
      )

      await user.type(screen.getByLabelText('login.checkCode.verificationCode'), '123456')
      await user.click(screen.getByRole('button', { name: 'login.checkCode.verify' }))

      await waitFor(() => {
        expect(navigation.router.replace).toHaveBeenCalledWith('/')
      })
      expect(locationReplace).not.toHaveBeenCalled()
    })
  })
})
