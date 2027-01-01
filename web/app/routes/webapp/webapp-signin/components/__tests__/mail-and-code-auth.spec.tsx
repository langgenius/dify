import { render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import {
  COUNT_DOWN_TIME_MS,
  verificationCodeResendAtStorage,
} from '@/app/components/signin/storage'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import MailAndCodeAuth from '../mail-and-code-auth'

const navigation = createTestNavigation({
  url: `/webapp-signin?redirect_url=${encodeURIComponent('/chatbot/test-app')}`,
})
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const sendWebAppEMailLoginCodeMock = vi.fn()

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
    verificationCodeResendAtStorage.reset()
    sendWebAppEMailLoginCodeMock
      .mockReset()
      .mockResolvedValue({ result: 'success', data: 'token-abc' })
  })

  afterEach(() => {
    verificationCodeResendAtStorage.reset()
  })

  it('submits from the email field through the native form', async () => {
    const user = userEvent.setup()
    const before = Date.now()
    render(<MailAndCodeAuthHost />)

    const emailInput = screen.getByRole('textbox', { name: 'login.email' })

    await user.type(emailInput, 'user@example.com{Enter}')

    await waitFor(() => {
      expect(sendWebAppEMailLoginCodeMock).toHaveBeenCalledTimes(1)
    })
    expect(sendWebAppEMailLoginCodeMock).toHaveBeenCalledWith({
      body: { email: 'user@example.com', language: 'en-US' },
    })
    const after = Date.now()
    const resendAt = verificationCodeResendAtStorage.get()
    expect(resendAt).not.toBeNull()
    expect(resendAt!).toBeGreaterThanOrEqual(before + COUNT_DOWN_TIME_MS)
    expect(resendAt!).toBeLessThanOrEqual(after + COUNT_DOWN_TIME_MS)
    const destination = new URL(navigation.router.push.mock.calls[0]![0], window.location.origin)
    expect(destination.pathname).toBe('/webapp-signin/check-code')
    expect(decodeURIComponent(destination.searchParams.get('email')!)).toBe('user@example.com')
    expect(destination.searchParams.get('token')).toBe('token-abc')
    expect(destination.searchParams.get('redirect_url')).toBe('/chatbot/test-app')
  })
})
