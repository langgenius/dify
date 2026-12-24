import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vite-plus/test'
import { toast } from '@/app/notifications'
import { createHttpError } from '@/service/http-error'
import OneMoreStep from '../one-more-step'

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

const mockReplace = vi.fn()
const mockSubmitOneMoreStep = vi.fn()

const mockNavigation = mockRouter.navigation
const mockUseSearchParams = mockRouter.searchParams

describe('OneMoreStep', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockNavigation.mockReturnValue({ replace: mockReplace })
    mockUseSearchParams.mockReturnValue(
      new URLSearchParams('invitation_code=invite-code&redirect_url=%2Fapps%3Ftag%3Dworkflow'),
    )
    mockSubmitOneMoreStep.mockResolvedValue({ result: 'success' })
  })

  // Successful account initialization returns users to their original console destination.
  describe('Post-registration redirect', () => {
    it('should return to the requested console page when account initialization succeeds', async () => {
      const user = userEvent.setup()
      const queryClient = new QueryClient()
      onTestFinished(() => queryClient.clear())
      render(
        <QueryClientProvider client={queryClient}>
          <OneMoreStep />
        </QueryClientProvider>,
      )

      expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument()
      const invitation = screen.getByRole('textbox', { name: 'login.invitationCode' })
      expect(invitation).toHaveValue('invite-code')
      await user.clear(invitation)
      await user.type(invitation, ' updated-invite {Enter}')

      await waitFor(() => {
        expect(mockReplace).toHaveBeenCalledWith('/apps?tag=workflow')
      })
      expect(mockSubmitOneMoreStep).toHaveBeenCalledWith({
        body: {
          invitation_code: 'updated-invite',
          interface_language: 'en-US',
          timezone: 'Asia/Shanghai',
        },
      })
    })
  })

  describe('Submission failure', () => {
    it.each([
      {
        name: 'the invitation code message for an invalid code',
        error: createHttpError(new Response(null, { status: 400 }), {
          code: 'invalid_invitation_code',
          message: 'Invalid invitation code.',
          status: 400,
        }),
        expected: 'login.invalidInvitationCode',
      },
      {
        name: 'the translated message for another documented failure',
        error: createHttpError(new Response(null, { status: 400 }), {
          code: 'account_already_inited',
          message: 'Server says why',
          status: 400,
        }),
        expected: 'requestErrors.code.account_already_inited',
      },
      {
        name: 'the action failure for an unknown code',
        error: createHttpError(new Response(null, { status: 400 }), {
          code: 'bad_request',
          message: 'Server says why',
        }),
        expected: 'common.api.actionFailed',
      },
      {
        name: 'the network reason without a connection',
        error: new TypeError('Failed to fetch'),
        expected: 'requestErrors.generic.network',
      },
    ])('should show $name', async ({ error, expected }) => {
      const toastError = vi.spyOn(toast, 'error')
      mockSubmitOneMoreStep.mockRejectedValueOnce(error)
      const user = userEvent.setup()
      const queryClient = new QueryClient()
      onTestFinished(() => queryClient.clear())
      render(
        <QueryClientProvider client={queryClient}>
          <OneMoreStep />
        </QueryClientProvider>,
      )

      await user.type(screen.getByRole('textbox', { name: 'login.invitationCode' }), '{Enter}')

      await waitFor(() => expect(toastError).toHaveBeenCalledWith(expected))
      expect(mockReplace).not.toHaveBeenCalled()
    })
  })
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  const { account } = await import('@dify/contracts/api/console/account/orpc.gen')
  const { validateDefinedErrors } = await import('@/service/console/defined-errors')
  const validate = validateDefinedErrors({ account })
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'account.init.post': (input) =>
        validate({
          context: {},
          input,
          path: ['account', 'init', 'post'],
          next: () => mockSubmitOneMoreStep(input),
        }),
    }),
  }
})
