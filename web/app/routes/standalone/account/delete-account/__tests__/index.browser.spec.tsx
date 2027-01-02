import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  COUNT_DOWN_TIME_MS,
  verificationCodeResendAtStorage,
} from '@/app/components/signin/storage'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import DeleteAccount from '../index'

const fake = setupFakeApi(() => ({
  console: {
    account: {
      delete: {
        verify: {
          get: () => ({ result: 'success', data: 'deletion-token' }),
        },
      },
    },
  },
}))

beforeEach(() => {
  verificationCodeResendAtStorage.reset()
})

afterEach(() => {
  verificationCodeResendAtStorage.reset()
})

it('starts the resend countdown when the account deletion verification email is sent', async () => {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { email: 'owner@example.com' },
  })
  const before = Date.now()
  const screen = await render(
    <ConsoleProvider>
      <DeleteAccount onCancel={vi.fn()} onConfirm={vi.fn()} />
    </ConsoleProvider>,
  )

  const emailInput = screen.getByRole('textbox', { name: 'accountSettings.account.deleteLabel' })
  await userEvent.fill(emailInput, 'owner@example.com')
  await userEvent.click(
    screen.getByRole('button', { name: 'accountSettings.account.sendVerificationButton' }),
  )

  await vi.waitFor(() => expect(fake.console.account.delete.verify.get).toHaveBeenCalledTimes(1))
  await expect
    .element(screen.getByLabelText('accountSettings.account.verificationLabel'))
    .toBeInTheDocument()
  const after = Date.now()
  const resendAt = verificationCodeResendAtStorage.get()
  expect(resendAt).not.toBeNull()
  expect(resendAt!).toBeGreaterThanOrEqual(before + COUNT_DOWN_TIME_MS)
  expect(resendAt!).toBeLessThanOrEqual(after + COUNT_DOWN_TIME_MS)
  await expect
    .element(screen.getByRole('button', { name: 'login.checkCode.resend' }))
    .not.toBeInTheDocument()
})
