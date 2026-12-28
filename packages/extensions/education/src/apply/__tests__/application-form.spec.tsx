import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import type { MyPermissionsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { consoleQuery } from '@dify/web-sdk/console'
import { toast } from '@dify/web-sdk/notifications'
import { ORPCError } from '@orpc/client'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { render as renderWithoutRouter } from '@/test/console/render'
import { createWorkspacePermissionsFixture } from '@/test/console/workspace-permissions'
import { createDeferred } from '@/test/deferred'
import { createRouterTestRenderer } from '@/test/navigation'
import EducationApplyPage from '../application-form'

const render = createRouterTestRenderer(renderWithoutRouter)

let mockConsoleState: Record<string, unknown> = {}
const mockGetSubscription = vi.hoisted(() => vi.fn())
const mockGetMyPermissions = vi.hoisted(() => vi.fn())
const mockEducationAdd = vi.hoisted(() => vi.fn())
const mockSwitchWorkspace = vi.hoisted(() => vi.fn())
const mockWorkspaces = vi.hoisted(() => [
  {
    id: 'workspace-1',
    name: 'Workspace One',
    current: true,
    plan: 'sandbox',
  },
  {
    id: 'workspace-2',
    name: 'Workspace Two',
    current: false,
    plan: 'sandbox',
  },
])

vi.mock('@/context/workspace-state', async () => {
  const { createWorkspaceStateModuleMock } = await import('@/test/console/state-fixture')
  return createWorkspaceStateModuleMock(() => mockConsoleState)
})

vi.mock('@dify/web-sdk/hooks', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@dify/web-sdk/hooks')>()),
  useAsyncWindowOpen: () => vi.fn(),
}))

vi.mock('@/service/common-queries', () => ({
  logoutMutationOptions: () => ({ mutationFn: vi.fn() }),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'billing.subscription.get': mockGetSubscription,
      'account.education.autocomplete.get': async () => ({
        curr_page: 0,
        data: [],
        has_next: false,
      }),
      'account.education.post': mockEducationAdd,
      'account.education.get': async () => ({ is_student: true }),
      'workspaces.get': async () => ({ workspaces: mockWorkspaces }),
      'workspaces.current.rbac.myPermissions.get': mockGetMyPermissions,
      'workspaces.switch.post': mockSwitchWorkspace,
    }),
  }
})

const setupContext = (isCurrentWorkspaceManager: boolean) => {
  mockConsoleState = {
    currentWorkspace: { id: 'workspace-1', name: 'Workspace One' },
    isCurrentWorkspaceManager,
    userProfile: {
      name: 'Student',
      email: 'student@university.edu',
      avatar_url: '',
    },
  }
}

const renderPage = (
  isEducationAccount = true,
  {
    plan = 'sandbox',
    rbacEnabled = false,
    workspacePermissionKeys = [],
  }: {
    plan?: 'sandbox' | 'professional' | 'team'
    rbacEnabled?: boolean
    workspacePermissionKeys?: string[] | null
  } = {},
) => {
  const queryClient = createConsoleQueryClient({ caches: createErrorToastCaches() })
  const { wrapper } = createConsoleQueryWrapper({
    queryClient,
    accountProfile: mockConsoleState.userProfile as Partial<GetAccountProfileResponse>,
    educationStatus: { is_student: isEducationAccount },
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: rbacEnabled },
    workspacePermissionKeys,
  })
  return {
    queryClient,
    ...render(<EducationApplyPage token="education-token" plan={plan} />, {
      wrapper,
    }),
  }
}

describe('EducationApplyPage billing boundary', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.spyOn(toast, 'error').mockImplementation(() => 'toast-id')
    mockGetSubscription.mockResolvedValue({ url: window.location.href })
    mockSwitchWorkspace.mockResolvedValue(undefined)
    vi.stubGlobal('location', {
      href: 'https://console.example.com/education/apply?token=education-token',
      reload: vi.fn(),
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('lets workspace managers apply the education coupon at checkout', async () => {
    setupContext(true)
    const user = userEvent.setup()
    renderPage()

    await user.click(screen.getByRole('button', { name: 'education.useEducationDiscount' }))

    await waitFor(() => {
      expect(mockGetSubscription).toHaveBeenCalledWith({
        query: { plan: 'professional', interval: 'year' },
      })
    })
  })

  it('explains a checkout failure by its error code', async () => {
    setupContext(true)
    mockGetSubscription.mockRejectedValue(
      new ORPCError('billing_unavailable', {
        defined: true,
        status: 503,
        message: 'Backend text',
        data: { code: 'billing_unavailable' },
      }),
    )
    const user = userEvent.setup()
    renderPage()

    await user.click(screen.getByRole('button', { name: 'education.useEducationDiscount' }))

    await waitFor(() =>
      expect(vi.mocked(toast.error)).toHaveBeenCalledWith('requestErrors.code.billing_unavailable'),
    )
  })

  it('shows non-manager members that they cannot apply the coupon to payment', () => {
    setupContext(false)
    renderPage()

    expect(
      screen.getByText('education.applied.noPaymentPermission.description'),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'education.useEducationDiscount' }),
    ).not.toBeInTheDocument()
  })

  it('enforces billing.manage under RBAC for Sandbox education checkout', () => {
    setupContext(false)
    renderPage(true, { rbacEnabled: true, workspacePermissionKeys: ['billing.manage'] })
    expect(
      screen.getByRole('button', { name: 'education.useEducationDiscount' }),
    ).toBeInTheDocument()
  })

  it('blocks Sandbox education checkout under RBAC without billing.manage', () => {
    setupContext(true)
    renderPage(true, {
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.subscription.manage'],
    })
    expect(
      screen.getByText('education.applied.noPaymentPermission.description'),
    ).toBeInTheDocument()
  })

  it('enforces billing.subscription.manage under RBAC for active-subscription billing portal access', () => {
    setupContext(false)
    renderPage(true, {
      plan: 'professional',
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.subscription.manage'],
    })
    expect(screen.getByText('education.applied.activeSubscription.description')).toBeInTheDocument()
  })

  it('waits for RBAC permissions while pending instead of showing no payment permission', async () => {
    setupContext(true)
    const pendingPermissions = createDeferred<MyPermissionsResponse>()
    mockGetMyPermissions.mockReturnValue(pendingPermissions.promise)

    renderPage(true, {
      rbacEnabled: true,
      workspacePermissionKeys: null,
    })

    expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
    expect(
      screen.queryByText('education.applied.noPaymentPermission.description'),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'education.useEducationDiscount' }),
    ).not.toBeInTheDocument()

    await act(async () => {
      pendingPermissions.resolve(createWorkspacePermissionsFixture(['billing.manage']))
    })

    expect(
      await screen.findByRole('button', { name: 'education.useEducationDiscount' }),
    ).toBeInTheDocument()
  })

  it('shows a retryable error instead of no payment permission when RBAC permissions fail to load', async () => {
    setupContext(true)
    const retryPermissions = createDeferred<MyPermissionsResponse>()
    mockGetMyPermissions
      .mockRejectedValueOnce(new Error('Permission service unavailable'))
      .mockReturnValueOnce(retryPermissions.promise)

    const user = userEvent.setup()
    renderPage(true, {
      rbacEnabled: true,
      workspacePermissionKeys: null,
    })

    expect(await screen.findByRole('alert')).toHaveTextContent('common.error')
    expect(
      screen.queryByText('education.applied.noPaymentPermission.description'),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

    expect(await screen.findByRole('status', { name: 'common.loading' })).toBeInTheDocument()

    await act(async () => {
      retryPermissions.resolve(createWorkspacePermissionsFixture(['billing.manage']))
    })

    expect(
      await screen.findByRole('button', { name: 'education.useEducationDiscount' }),
    ).toBeInTheDocument()
    expect(mockGetMyPermissions).toHaveBeenCalledTimes(2)
  })

  it('keeps loaded RBAC permissions when a background refetch fails', async () => {
    setupContext(false)
    mockGetMyPermissions.mockRejectedValueOnce(new Error('Background refetch failed'))

    const { queryClient } = renderPage(true, {
      rbacEnabled: true,
      workspacePermissionKeys: ['billing.manage'],
    })

    expect(
      screen.getByRole('button', { name: 'education.useEducationDiscount' }),
    ).toBeInTheDocument()

    await act(async () => {
      await queryClient.refetchQueries({
        queryKey: consoleQuery.workspaces.current.rbac.myPermissions.get.queryKey(),
      })
    })

    expect(mockGetMyPermissions).toHaveBeenCalledTimes(1)
    expect(
      screen.getByRole('button', { name: 'education.useEducationDiscount' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('reloads the current URL after switching workspaces', async () => {
    setupContext(true)
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('combobox'))
    await user.click(await screen.findByRole('option', { name: /Workspace Two/ }))

    await waitFor(() => {
      expect(mockSwitchWorkspace.mock.calls[0]?.[0]).toEqual({
        body: { tenant_id: 'workspace-2' },
      })
      expect(globalThis.location.reload).toHaveBeenCalledTimes(1)
    })
  })

  it('disables workspace selection while switching and recovers after a failure', async () => {
    setupContext(true)
    let rejectSwitch!: (error: Error) => void
    mockSwitchWorkspace.mockImplementation(
      () =>
        new Promise((_, reject) => {
          rejectSwitch = reject
        }),
    )
    const user = userEvent.setup()
    renderPage()

    const selector = await screen.findByRole('combobox')
    await user.click(selector)
    await user.click(await screen.findByRole('option', { name: /Workspace Two/ }))

    await waitFor(() => {
      expect(selector).toBeDisabled()
    })

    rejectSwitch(new Error('switch failed'))

    await waitFor(() => {
      expect(selector).toBeEnabled()
      expect(vi.mocked(toast.error)).toHaveBeenCalledWith('switch failed')
    })
    expect(globalThis.location.reload).not.toHaveBeenCalled()
  })

  it('requires every education agreement before submitting an application', async () => {
    setupContext(true)
    mockEducationAdd.mockResolvedValue({ message: 'success' })
    const user = userEvent.setup()
    renderPage(false)

    const submitButton = screen.getByRole('button', { name: 'education.submit' })
    await user.type(
      screen.getByRole('combobox', { name: 'education.form.schoolName.title' }),
      'DifyUniversity',
    )
    await user.keyboard('{Escape}')
    expect(
      screen.getByRole('radiogroup', { name: 'education.form.schoolRole.title' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radio', { name: 'education.form.schoolRole.option.student' }),
    ).toBeChecked()
    await user.click(screen.getByRole('checkbox', { name: 'education.form.terms.option.age' }))
    await user.click(screen.getByRole('checkbox', { name: 'education.form.terms.option.inSchool' }))

    expect(submitButton).toBeDisabled()

    await user.click(
      screen.getByRole('checkbox', { name: 'education.form.terms.option.personalUse' }),
    )

    expect(submitButton).toBeEnabled()

    await user.click(submitButton)

    await waitFor(() => {
      expect(mockEducationAdd.mock.calls[0]?.[0]).toEqual({
        body: {
          token: 'education-token',
          role: 'Student',
          institution: 'DifyUniversity',
        },
      })
    })
    expect(
      await screen.findByRole('button', { name: 'education.useEducationDiscount' }),
    ).toBeInTheDocument()
  })

  it.each([
    ['education_activate_failed', 400, 'education.activateFailed'],
    ['education_activate_limit', 429, 'education.tooManyAttempts'],
    ['billing_request_in_progress', 429, 'billing.errors.requestInProgress'],
    ['billing_unavailable', 503, 'billing.errors.unavailable'],
    ['billing_operation_failed', 502, 'billing.errors.operationFailed'],
  ])(
    'explains a %s application failure next to the submit button',
    async (code, status, message) => {
      setupContext(true)
      mockEducationAdd.mockRejectedValue(
        new ORPCError(code, { defined: true, status, message: 'Backend text' }),
      )
      const user = userEvent.setup()
      renderPage(false)

      await user.type(
        screen.getByRole('combobox', { name: 'education.form.schoolName.title' }),
        'DifyUniversity',
      )
      await user.keyboard('{Escape}')
      await user.click(screen.getByRole('checkbox', { name: 'education.form.terms.option.age' }))
      await user.click(
        screen.getByRole('checkbox', { name: 'education.form.terms.option.inSchool' }),
      )
      await user.click(
        screen.getByRole('checkbox', { name: 'education.form.terms.option.personalUse' }),
      )
      await user.click(screen.getByRole('button', { name: 'education.submit' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(message)
      expect(screen.queryByText('Backend text')).not.toBeInTheDocument()
      expect(vi.mocked(toast.error)).not.toHaveBeenCalled()
      expect(screen.getByRole('button', { name: 'education.submit' })).toBeInTheDocument()
    },
  )
})
