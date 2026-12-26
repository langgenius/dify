import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { webAppClient } from '@/service/webapp'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { Component as ChangePasswordForm } from '../set-password.route'

const navigation = createTestNavigation({
  url: '/webapp-reset-password/set-password?token=reset-token',
})
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

vi.mock('@/service/webapp', () => ({
  webAppClient: {
    forgotPassword: {
      resets: {
        post: vi.fn(),
      },
    },
  },
}))

describe('Webapp Reset Password Set Password Page', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(webAppClient.forgotPassword.resets.post).mockResolvedValue({ result: 'success' })
  })

  it('reconciles the route title initially and updates it after a successful reset', async () => {
    const user = userEvent.setup()
    render(<ChangePasswordForm />)

    expect(document.title).toContain('login.changePassword')

    await user.type(screen.getByLabelText('accountSettings.account.newPassword'), 'ValidPass123!')
    await user.type(
      screen.getByLabelText('accountSettings.account.confirmPassword'),
      'ValidPass123!',
    )
    await user.click(screen.getByRole('button', { name: 'login.changePasswordBtn' }))
    expect(webAppClient.forgotPassword.resets.post).toHaveBeenCalledWith({
      body: {
        token: 'reset-token',
        new_password: 'ValidPass123!',
        password_confirm: 'ValidPass123!',
      },
    })

    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
        'login.passwordChangedTip',
      )
    })
    expect(document.title).toContain('login.passwordChangedTip')
  })
})
