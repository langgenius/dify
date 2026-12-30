import type { TurnstileApi, TurnstileRenderOptions } from '../turnstile'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import {
  COUNT_DOWN_TIME_MS,
  verificationCodeResendAtStorage,
} from '@/app/components/signin/storage'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import MailAndCodeAuth from '../mail-and-code-auth'

const navigation = createTestNavigation({ url: '/signin' })
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const mocks = vi.hoisted(() => ({
  remove: vi.fn<TurnstileApi['remove']>(),
  render: vi.fn<TurnstileApi['render']>(),
  reset: vi.fn<TurnstileApi['reset']>(),
  sendEMailLoginCode: vi.fn(),
  turnstileSiteKey: 'site-key-for-tests',
}))

let turnstileOptions: TurnstileRenderOptions | undefined

function MailAndCodeAuthHost() {
  const [email, setEmail] = useState('')
  return <MailAndCodeAuth email={email} onEmailChange={setEmail} isInvite={false} />
}

const renderMailAndCodeAuth = (deploymentEdition: 'CLOUD' | 'COMMUNITY' = 'CLOUD') =>
  renderWithConsoleQuery(<MailAndCodeAuthHost />, {
    systemFeatures: { deployment_edition: deploymentEdition },
  })

vi.mock('@/app/components/base/script', async () => {
  const { useEffect } = await vi.importActual<typeof import('react')>('react')

  function ScriptMock({ onReady }: { onReady?: () => void }) {
    useEffect(() => {
      onReady?.()
    }, [onReady])
    return null
  }

  return {
    Script: ScriptMock,
  }
})

vi.mock('@/config', async () => {
  const actual = await vi.importActual<typeof import('@/config')>('@/config')
  return {
    ...actual,
    get TURNSTILE_SITE_KEY() {
      return mocks.turnstileSiteKey
    },
  }
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'emailCodeLogin.post': mocks.sendEMailLoginCode,
    }),
  }
})

describe('MailAndCodeAuth', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    verificationCodeResendAtStorage.reset()
    turnstileOptions = undefined
    mocks.turnstileSiteKey = 'site-key-for-tests'
    navigation.navigate('?')
    mocks.render.mockImplementation((_container: HTMLElement, options: TurnstileRenderOptions) => {
      turnstileOptions = options
      return 'widget-id'
    })
    mocks.sendEMailLoginCode.mockResolvedValue({ result: 'success', data: 'login-token' })
    vi.stubGlobal('turnstile', { remove: mocks.remove, render: mocks.render, reset: mocks.reset })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    verificationCodeResendAtStorage.reset()
  })

  it('sends End User mode and preserves the handoff parameters on the verification page', async () => {
    const user = userEvent.setup()
    const target = {
      is_end_user: '1',
      redirect_url: 'https://app.example/chat/my-webapp',
    }
    navigation.navigate(`?${new URLSearchParams(target)}`)
    renderMailAndCodeAuth('COMMUNITY')

    await user.type(screen.getByRole('textbox', { name: 'login.email' }), 'account@example.com')
    await user.click(screen.getByRole('button', { name: 'login.signup.verifyMail' }))

    await waitFor(() => expect(navigation.router.push).toHaveBeenCalledOnce())
    expect(mocks.sendEMailLoginCode).toHaveBeenCalledWith({
      body: { email: 'account@example.com', language: 'en-US', mode: 'end_user' },
    })
    const destination = new URL(navigation.router.push.mock.calls[0]![0], window.location.origin)
    expect(destination.pathname).toBe('/signin/check-code')
    for (const [key, value] of Object.entries(target))
      expect(destination.searchParams.get(key)).toBe(value)
  })

  it('enables SaaS email-code login only while Turnstile verification is valid', async () => {
    const user = userEvent.setup()
    renderMailAndCodeAuth()

    await user.type(screen.getByRole('textbox', { name: 'login.email' }), 'user@example.com')
    const continueButton = screen.getByRole('button', { name: 'login.signup.verifyMail' })

    await waitFor(() => {
      expect(mocks.render).toHaveBeenCalledTimes(1)
    })
    expect(turnstileOptions).toMatchObject({
      sitekey: 'site-key-for-tests',
      action: 'signin_code',
    })
    expect(continueButton).toBeDisabled()

    act(() => {
      turnstileOptions?.callback('turnstile-token')
    })
    expect(continueButton).toBeEnabled()

    act(() => {
      turnstileOptions?.['expired-callback']()
    })
    expect(continueButton).toBeDisabled()

    act(() => {
      turnstileOptions?.callback('fresh-turnstile-token')
      turnstileOptions?.['error-callback']('network-error')
    })
    expect(continueButton).toBeDisabled()

    act(() => {
      turnstileOptions?.callback('another-turnstile-token')
      turnstileOptions?.['timeout-callback']()
    })
    expect(continueButton).toBeDisabled()
  })

  it('submits the SaaS email-code login after Turnstile verification succeeds', async () => {
    const user = userEvent.setup()
    const before = Date.now()
    renderMailAndCodeAuth()

    await user.type(screen.getByRole('textbox', { name: 'login.email' }), 'user@example.com')
    await waitFor(() => {
      expect(turnstileOptions).toBeDefined()
    })
    act(() => {
      turnstileOptions?.callback('turnstile-token')
    })
    await user.click(screen.getByRole('button', { name: 'login.signup.verifyMail' }))

    await waitFor(() => {
      expect(mocks.sendEMailLoginCode).toHaveBeenCalledWith({
        body: { email: 'user@example.com', language: 'en-US', turnstile_token: 'turnstile-token' },
      })
    })
    const after = Date.now()
    const resendAt = verificationCodeResendAtStorage.get()
    expect(resendAt).not.toBeNull()
    expect(resendAt!).toBeGreaterThanOrEqual(before + COUNT_DOWN_TIME_MS)
    expect(resendAt!).toBeLessThanOrEqual(after + COUNT_DOWN_TIME_MS)
    const destination = new URL(navigation.router.push.mock.calls[0]![0], 'https://dify.test')
    expect(destination.pathname).toBe('/signin/check-code')
    expect(decodeURIComponent(destination.searchParams.get('email')!)).toBe('user@example.com')
  })

  it('requires a fresh Turnstile token after an email-code request fails', async () => {
    const user = userEvent.setup()
    vi.spyOn(console, 'error').mockImplementation(() => {})
    mocks.sendEMailLoginCode
      .mockRejectedValueOnce(new Error('email send failed'))
      .mockResolvedValueOnce({ result: 'success', data: 'login-token' })
    renderMailAndCodeAuth()

    await user.type(screen.getByRole('textbox', { name: 'login.email' }), 'user@example.com')
    await waitFor(() => {
      expect(turnstileOptions).toBeDefined()
    })
    act(() => {
      turnstileOptions?.callback('consumed-turnstile-token')
    })
    const continueButton = screen.getByRole('button', { name: 'login.signup.verifyMail' })
    await user.click(continueButton)

    await waitFor(() => {
      expect(mocks.sendEMailLoginCode).toHaveBeenCalledWith({
        body: {
          email: 'user@example.com',
          language: 'en-US',
          turnstile_token: 'consumed-turnstile-token',
        },
      })
    })
    await waitFor(() => {
      expect(continueButton).toBeDisabled()
      expect(mocks.reset).toHaveBeenCalledWith('widget-id')
      expect(mocks.render).toHaveBeenCalledTimes(1)
    })

    act(() => {
      turnstileOptions?.callback('fresh-turnstile-token')
    })
    expect(continueButton).toBeEnabled()
    await user.click(continueButton)

    await waitFor(() => {
      expect(mocks.sendEMailLoginCode).toHaveBeenLastCalledWith({
        body: {
          email: 'user@example.com',
          language: 'en-US',
          turnstile_token: 'fresh-turnstile-token',
        },
      })
    })
    expect(navigation.router.push).toHaveBeenCalledWith(
      expect.stringContaining('/signin/check-code?'),
    )
  })

  it('keeps non-SaaS email-code login independent of Turnstile', async () => {
    const user = userEvent.setup()
    renderMailAndCodeAuth('COMMUNITY')

    await user.type(screen.getByRole('textbox', { name: 'login.email' }), 'user@example.com')

    expect(screen.getByRole('button', { name: 'login.signup.verifyMail' })).toBeEnabled()
    expect(mocks.render).not.toHaveBeenCalled()
  })

  it('associates one localized error with an invalid email', async () => {
    const user = userEvent.setup()
    renderMailAndCodeAuth('COMMUNITY')

    const emailInput = screen.getByRole('textbox', { name: 'login.email' })
    await user.type(emailInput, 'invalid-email{Enter}')

    const errors = await screen.findAllByText('login.error.emailInValid')
    expect(errors).toHaveLength(1)
    expect(emailInput).toHaveAttribute('aria-invalid', 'true')
    expect(emailInput).toHaveAccessibleDescription('login.error.emailInValid')
    expect(mocks.sendEMailLoginCode).not.toHaveBeenCalled()
  })

  it('keeps SaaS email-code login disabled when the Turnstile site key is missing', async () => {
    const user = userEvent.setup()
    mocks.turnstileSiteKey = ''
    renderMailAndCodeAuth()

    await user.type(screen.getByRole('textbox', { name: 'login.email' }), 'user@example.com')

    expect(screen.getByRole('button', { name: 'login.signup.verifyMail' })).toBeDisabled()
    expect(mocks.render).not.toHaveBeenCalled()
  })
})
