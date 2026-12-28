import type { TestNavigation } from '@/test/navigation'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  startVerificationCodeCountdown,
  verificationCodeResendAtStorage,
} from '@/app/components/signin/storage'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { Component as CheckCodePage } from '../check-code.route'

let navigation: TestNavigation

async function renderPage() {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper()
  navigation = createTestNavigation({
    url: '/reset-password/check-code?email=user%40example.com&token=email-token',
  })
  const { NavigationProvider } = navigation
  return render(
    <NavigationProvider>
      <ConsoleProvider>
        <CheckCodePage />
      </ConsoleProvider>
    </NavigationProvider>,
  )
}

const fake = setupFakeApi(() => ({
  console: {
    forgotPassword: {
      validity: {
        post: () => ({ email: 'user@example.com', is_valid: true, token: 'verified-token' }),
      },
    },
  },
}))

beforeEach(() => {
  startVerificationCodeCountdown()
})

afterEach(() => {
  verificationCodeResendAtStorage.reset()
})

it('focuses the one-time code field and submits the native form with Enter', async () => {
  const screen = await renderPage()
  const code = screen.getByRole('textbox', {
    name: 'login.checkCode.verificationCode',
  })

  await expect.element(code).toHaveFocus()
  await expect.element(code).toHaveAttribute('inputmode', 'numeric')
  await expect.element(code).toHaveAttribute('autocomplete', 'one-time-code')
  await userEvent.fill(code, '123456')
  await userEvent.keyboard('{Enter}')

  await vi.waitFor(() =>
    expect(fake.console.forgotPassword.validity.post).toHaveBeenCalledWith({
      body: {
        code: '123456',
        email: 'user@example.com',
        token: 'email-token',
      },
    }),
  )
  await vi.waitFor(() => expect(navigation.router.push).toHaveBeenCalled())
  expect(navigation.router.push).toHaveBeenCalledWith(
    '/reset-password/set-password?email=user%40example.com&token=verified-token',
  )
})

it('keeps native pattern failure associated with the focused code field', async () => {
  const screen = await renderPage()
  const code = screen.getByRole('textbox', {
    name: 'login.checkCode.verificationCode',
  })

  await userEvent.fill(code, '123')
  await userEvent.keyboard('{Enter}')

  await expect.element(code).toHaveAttribute('aria-invalid', 'true')
  await expect.element(code).toHaveAccessibleDescription('login.checkCode.invalidCode')
  await expect.element(code).toHaveFocus()
  expect((code.element() as HTMLInputElement).validity.patternMismatch).toBe(true)
  expect(fake.console.forgotPassword.validity.post).not.toHaveBeenCalled()
})
