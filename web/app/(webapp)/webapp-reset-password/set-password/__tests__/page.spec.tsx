import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { webAppClient } from '@/service/webapp'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import ChangePasswordForm from '../page'

const mockRouter = vi.hoisted(() => ({
  navigation: vi.fn(),
  searchParams: vi.fn(),
}))

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    navigation: mockRouter.navigation,
    searchParams: mockRouter.searchParams,
  })
})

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
    mockRouter.navigation.mockReturnValue({ replace: vi.fn() })
    mockRouter.searchParams.mockReturnValue(new URLSearchParams({ token: 'reset-token' }))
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
