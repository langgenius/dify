import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import MailAndCodeAuth from '../mail-and-code-auth'

const pushMock = vi.fn()
const replaceMock = vi.fn()
const setCountdownLeftTimeMock = vi.fn()
const sendWebAppEMailLoginCodeMock = vi.fn()
const searchParams = new URLSearchParams({
  redirect_url: encodeURIComponent('/chatbot/test-app'),
})

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    navigation: () => ({ push: pushMock, replace: replaceMock }),
    searchParams: () => searchParams,
  })
})

vi.mock('@/app/components/signin/storage', () => ({
  COUNT_DOWN_TIME_MS: 60_000,
  useSetCountdownLeftTime: () => setCountdownLeftTimeMock,
}))

vi.mock('@/service/webapp', () => ({
  webAppClient: {
    emailCodeLogin: {
      post: (...args: unknown[]) => sendWebAppEMailLoginCodeMock(...args),
    },
  },
}))

function MailAndCodeAuthHost() {
  const [email, setEmail] = useState('')
  return <MailAndCodeAuth email={email} onEmailChange={setEmail} />
}

describe('MailAndCodeAuth', () => {
  beforeEach(() => {
    sendWebAppEMailLoginCodeMock
      .mockReset()
      .mockResolvedValue({ result: 'success', data: 'token-abc' })
  })

  it('submits from the email field through the native form', async () => {
    const user = userEvent.setup()
    render(<MailAndCodeAuthHost />)

    const emailInput = screen.getByRole('textbox', { name: 'login.email' })

    await user.type(emailInput, 'user@example.com{Enter}')

    await waitFor(() => {
      expect(sendWebAppEMailLoginCodeMock).toHaveBeenCalledTimes(1)
    })
    expect(sendWebAppEMailLoginCodeMock).toHaveBeenCalledWith({
      body: { email: 'user@example.com', language: 'en-US' },
    })
    expect(setCountdownLeftTimeMock).toHaveBeenCalledWith('60000')
    const destination = new URL(pushMock.mock.calls[0]![0], window.location.origin)
    expect(destination.pathname).toBe('/webapp-signin/check-code')
    expect(decodeURIComponent(destination.searchParams.get('email')!)).toBe('user@example.com')
    expect(destination.searchParams.get('token')).toBe('token-abc')
    expect(destination.searchParams.get('redirect_url')).toBe('/chatbot/test-app')
  })
})
