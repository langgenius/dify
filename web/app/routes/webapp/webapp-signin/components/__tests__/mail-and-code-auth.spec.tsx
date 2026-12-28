import { render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import MailAndCodeAuth from '../mail-and-code-auth'

const navigation = createTestNavigation({
  url: `/webapp-signin?redirect_url=${encodeURIComponent('/chatbot/test-app')}`,
})
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const setCountdownLeftTimeMock = vi.fn()
const sendWebAppEMailLoginCodeMock = vi.fn()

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
    const destination = new URL(navigation.router.push.mock.calls[0]![0], window.location.origin)
    expect(destination.pathname).toBe('/webapp-signin/check-code')
    expect(decodeURIComponent(destination.searchParams.get('email')!)).toBe('user@example.com')
    expect(destination.searchParams.get('token')).toBe('token-abc')
    expect(destination.searchParams.get('redirect_url')).toBe('/chatbot/test-app')
  })
})
