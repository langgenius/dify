import type { TestNavigation } from '@/test/navigation'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  COUNT_DOWN_TIME_MS,
  verificationCodeResendAtStorage,
} from '@/app/components/signin/storage'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { Component as WebAppResetPasswordPage } from '../reset-password.route'

let navigation: TestNavigation

async function renderPage() {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper()
  navigation = createTestNavigation({ url: '/webapp-reset-password' })
  const { NavigationProvider } = navigation
  return render(
    <NavigationProvider>
      <ConsoleProvider>
        <WebAppResetPasswordPage />
      </ConsoleProvider>
    </NavigationProvider>,
  )
}

const fake = setupFakeApi(() => ({
  console: {
    forgotPassword: {
      post: () => ({ result: 'success', data: 'webapp-reset-token' }),
    },
  },
}))

beforeEach(() => {
  verificationCodeResendAtStorage.reset()
})

afterEach(() => {
  verificationCodeResendAtStorage.reset()
})

it('writes the resend timestamp and navigates to check-code after sending the reset code', async () => {
  const before = Date.now()
  const screen = await renderPage()

  await userEvent.fill(screen.getByRole('textbox', { name: 'login.email' }), 'user@example.com')
  await userEvent.click(screen.getByRole('button', { name: 'login.sendVerificationCode' }))

  await vi.waitFor(() =>
    expect(fake.console.forgotPassword.post).toHaveBeenCalledWith({
      body: { email: 'user@example.com', language: 'en-US' },
    }),
  )
  await vi.waitFor(() => expect(navigation.router.push).toHaveBeenCalled())
  const after = Date.now()
  const resendAt = verificationCodeResendAtStorage.get()
  expect(resendAt).not.toBeNull()
  expect(resendAt!).toBeGreaterThanOrEqual(before + COUNT_DOWN_TIME_MS)
  expect(resendAt!).toBeLessThanOrEqual(after + COUNT_DOWN_TIME_MS)
  expect(navigation.router.push).toHaveBeenCalledWith(
    '/webapp-reset-password/check-code?token=webapp-reset-token&email=user%2540example.com',
  )
})
