import type { MockedFunction } from 'vite-plus/test'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocale } from '#i18n'
import {
  COUNT_DOWN_TIME_MS,
  verificationCodeResendAtStorage,
} from '@/app/components/signin/storage'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import SignupEmailForm from './input-mail'

const navigation = createTestNavigation({ url: '/signup' })
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const mockSubmitMail = vi.fn()
const mockOnSuccess = vi.fn()

vi.mock('#i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('#i18n')>()),
  useLocale: vi.fn(),
}))

const mockUseLocale = useLocale as MockedFunction<typeof useLocale>

const renderForm = ({
  brandingEnabled = false,
}: {
  brandingEnabled?: boolean
} = {}) => {
  mockUseLocale.mockReturnValue('en-US')
  return renderWithConsoleQuery(<SignupEmailForm onSuccess={mockOnSuccess} />, {
    systemFeatures: { branding: { enabled: brandingEnabled } },
  })
}

describe('InputMail Form', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    verificationCodeResendAtStorage.reset()
    navigation.navigate('?')
    mockSubmitMail.mockResolvedValue({ result: 'success', data: 'token' })
  })

  afterEach(() => {
    verificationCodeResendAtStorage.reset()
  })

  // Rendering baseline UI elements.

  // Prop-driven branding content visibility.
  describe('Props', () => {
    it('should show terms links when branding is disabled', () => {
      renderForm({ brandingEnabled: false })

      expect(screen.getByRole('link', { name: 'login.tos' })).toBeInTheDocument()
      expect(screen.getByRole('link', { name: 'login.pp' })).toBeInTheDocument()
    })

    it('should hide terms links when branding is enabled', () => {
      renderForm({ brandingEnabled: true })

      expect(screen.queryByRole('link', { name: 'login.tos' })).not.toBeInTheDocument()
      expect(screen.queryByRole('link', { name: 'login.pp' })).not.toBeInTheDocument()
    })
  })

  // Submission flow and mutation integration.
  describe('User Interactions', () => {
    it('should submit email, start the resend countdown, and call onSuccess when mutation succeeds', async () => {
      const user = userEvent.setup()
      const before = Date.now()
      renderForm()
      const input = screen.getByRole('textbox', { name: 'login.email' })

      await user.type(input, 'test@example.com{Enter}')

      expect(mockSubmitMail).toHaveBeenCalledWith({
        body: {
          email: 'test@example.com',
          language: 'en-US',
        },
      })
      expect(mockSubmitMail).toHaveBeenCalledTimes(1)

      await waitFor(() => {
        expect(mockOnSuccess).toHaveBeenCalledWith('test@example.com', 'token')
      })
      const after = Date.now()
      const resendAt = verificationCodeResendAtStorage.get()
      expect(resendAt).not.toBeNull()
      expect(resendAt!).toBeGreaterThanOrEqual(before + COUNT_DOWN_TIME_MS)
      expect(resendAt!).toBeLessThanOrEqual(after + COUNT_DOWN_TIME_MS)
    })
  })

  // Navigation between registration and login keeps the original destination.
  describe('Registration Navigation', () => {
    it('should preserve the current query when navigating to sign in', () => {
      navigation.navigate('?redirect_url=%2Fapps%3Ftag%3Dworkflow&source=pricing')

      renderForm()

      expect(screen.getByRole('link', { name: 'login.signup.signIn' })).toHaveAttribute(
        'href',
        '/signin?redirect_url=%2Fapps%3Ftag%3Dworkflow&source=pricing',
      )
    })
  })

  // Validation and failure paths.
  describe('Edge Cases', () => {
    it('should disable native validation so the translated error is shown', () => {
      // Regression for #39011: the email input is type="email", so the
      // browser runs native constraint validation on submit and reports
      // its own message in the browser language before the app's
      // translated error.emailInValid can run. The form must opt out.
      const { container } = renderForm()
      const form = container.querySelector('form')

      expect(form).not.toBeNull()
      expect(form).toHaveProperty('noValidate', true)
    })

    it('should block submission when email is invalid', async () => {
      const user = userEvent.setup()
      renderForm()
      const input = screen.getByLabelText('login.email')

      await user.type(input, 'invalid-email{Enter}')

      const error = await screen.findByText('login.error.emailInValid')
      expect(input).toHaveAttribute('aria-invalid', 'true')
      expect(input).toHaveAccessibleDescription(error.textContent ?? '')
      expect(input).toHaveFocus()
      expect(mockSubmitMail).not.toHaveBeenCalled()
      expect(mockOnSuccess).not.toHaveBeenCalled()
    })

    it('should not call onSuccess when mutation does not succeed', async () => {
      const user = userEvent.setup()
      mockSubmitMail.mockResolvedValue({ result: 'failed', data: 'token' })
      renderForm()
      const input = screen.getByLabelText('login.email')
      const button = screen.getByRole('button', { name: 'login.signup.verifyMail' })

      await user.type(input, 'test@example.com')
      await user.click(button)

      await waitFor(() => {
        expect(mockSubmitMail).toHaveBeenCalled()
      })
      expect(mockOnSuccess).not.toHaveBeenCalled()
      expect(verificationCodeResendAtStorage.get()).toBeNull()
    })
  })
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'emailRegister.sendEmail.post': (input) => mockSubmitMail(input),
    }),
  }
})
