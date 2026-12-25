import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { toast } from '@/app/notifications'
import { createBrowserRouterWrapper } from '@/test/browser-router'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import SignInPage from '../sign-in-page'

const navigationMocks = vi.hoisted(() => ({
  request: vi.fn(),
  basePath: '',
}))

vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: navigationMocks.request,
}))

vi.mock('@/app/components/base/amplitude/utils', () => ({ resetUser: vi.fn() }))
vi.mock('@/utils/var', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/utils/var')>()),
  get basePath() {
    return navigationMocks.basePath
  },
}))

vi.mock('../normal-form', () => ({
  default: () => <div>Sign-in form</div>,
}))

vi.mock('../one-more-step', () => ({
  default: () => <div>One more step</div>,
}))

function renderSignIn(
  searchParams = new URLSearchParams(),
  options?: Parameters<typeof renderWithConsoleQuery>[1],
) {
  const { router, wrapper: Router } = createBrowserRouterWrapper(`/signin?${searchParams}`)
  const view = renderWithConsoleQuery(
    <StrictMode>
      <Router>
        <SignInPage />
      </Router>
    </StrictMode>,
    options,
  )
  return { ...view, router }
}

describe('SignIn', () => {
  beforeEach(() => {
    navigationMocks.basePath = ''
    navigationMocks.request.mockReset()
    vi.restoreAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('shows account deletion feedback once and drops only its URL parameter', async () => {
    const info = vi.spyOn(toast, 'info').mockReturnValue('toast-id')
    const { router } = renderSignIn(
      new URLSearchParams({ account_deleted: 'true', other: 'value' }),
    )

    await waitFor(() => expect(window.location.search).toBe('?other=value'))
    expect(router.state.location.search).toBe('?other=value')
    expect(info).toHaveBeenCalledExactlyOnceWith('accountSettings.account.deleteSuccessTip')
  })

  it('renders the sign-in form by default', () => {
    renderSignIn()

    expect(screen.getByText('Sign-in form')).toBeInTheDocument()
  })

  it('renders the additional setup step when requested', () => {
    renderSignIn(new URLSearchParams({ step: 'next' }))

    expect(screen.getByText('One more step')).toBeInTheDocument()
  })

  // Native document replacement would unload the Browser Mode runner. Keep this
  // navigation assertion at the existing happy-dom page boundary.
  it.each([
    { destination: '/chat/current-app?conversation=existing#turn-2', appCode: 'current-app' },
    { destination: '/my-apps', appCode: undefined },
  ])('logs out after confirmation for $destination', async ({ destination, appCode }) => {
    const logout = createDeferred<Response>()
    navigationMocks.request.mockReturnValueOnce(logout.promise)
    navigationMocks.basePath = '/console'
    const searchParams = new URLSearchParams({
      is_end_user: '1',
      redirect_url: destination,
      code_challenge: 'a'.repeat(43),
      code_challenge_method: 'S256',
      switch_account: '1',
    })
    if (appCode) searchParams.set('app_code', appCode)
    const replace = vi.spyOn(window.location, 'replace').mockImplementation(() => {})
    renderSignIn(searchParams, { systemFeatures: { webapp_url: 'https://apps.example/web' } })

    const switchAccount = await screen.findByRole('button', { name: 'oauth.switchAccount' })
    expect(navigationMocks.request).not.toHaveBeenCalled()
    await userEvent.click(switchAccount)
    await vi.waitFor(() => expect(navigationMocks.request).toHaveBeenCalledOnce())
    expect(screen.queryByText('Sign-in form')).not.toBeInTheDocument()
    expect(replace).not.toHaveBeenCalled()

    logout.resolve(Response.json({ result: 'success' }))
    const expectedParams = new URLSearchParams(searchParams)
    expectedParams.delete('switch_account')
    await vi.waitFor(() =>
      expect(replace).toHaveBeenCalledExactlyOnceWith(
        `/console/signin?${expectedParams.toString()}`,
      ),
    )
    expect(screen.queryByText('Sign-in form')).not.toBeInTheDocument()
  })

  it('does not end the Console session without a valid end-user login context', () => {
    renderSignIn(new URLSearchParams({ switch_account: '1' }))

    expect(screen.getByText('Sign-in form')).toBeInTheDocument()
    expect(navigationMocks.request).not.toHaveBeenCalled()
  })
})
