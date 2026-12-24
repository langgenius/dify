import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import SSOAuth from '../sso-auth'

const mocks = vi.hoisted(() => ({
  assign: vi.fn(),
  searchParams: new URLSearchParams(),
  toastError: vi.fn(),
}))

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    searchParams: () => mocks.searchParams,
  })
})

vi.mock('@/app/notifications', () => ({
  toast: { error: mocks.toastError },
}))

const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

const clickSSOButton = async () => {
  const user = userEvent.setup()
  const button = screen.getByRole('button', { name: 'login.withSSO' })
  await user.click(button)
  return button
}

afterEach(() => {
  vi.restoreAllMocks()
  for (const key of ['user-oidc-state', 'user-oauth2-state'])
    document.cookie = `${key}=; Max-Age=0; Path=/`
})

describe('SSOAuth', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.clearAllMocks()
    vi.spyOn(window.location, 'assign').mockImplementation(mocks.assign)
    mocks.searchParams = new URLSearchParams()
  })

  async function expectSSORedirectWithoutInvite(protocol: 'saml' | 'oidc' | 'oauth2') {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(jsonResponse({ url: 'https://idp.example.com/login', state: 'state' }))
    render(<SSOAuth protocol={protocol} />)

    await clickSSOButton()

    await waitFor(() => expect(mocks.assign).toHaveBeenCalledWith('https://idp.example.com/login'))
    const requestUrl = new URL((fetchSpy.mock.calls[0]![0] as Request).url)
    expect(requestUrl.pathname).toContain(`/enterprise/sso/${protocol}/login`)
    expect(requestUrl.search).toBe('')
    expect(mocks.toastError).not.toHaveBeenCalled()
  }

  it('should redirect to the saml provider url on success without an invite token or state cookie', async () => {
    await expectSSORedirectWithoutInvite('saml')
    expect(document.cookie).not.toContain('user-saml-state')
  })

  it.each(['oidc', 'oauth2'] as const)(
    'should redirect to the %s provider url and set the state cookie on success without an invite token',
    async (protocol) => {
      await expectSSORedirectWithoutInvite(protocol)
      expect(document.cookie).toContain(`user-${protocol}-state=state`)
    },
  )

  it.each(['saml', 'oidc', 'oauth2'] as const)(
    'should forward the invite token for %s when present',
    async (protocol) => {
      mocks.searchParams = new URLSearchParams({
        invite_token: encodeURIComponent('a+b/c=d&next=/apps'),
      })
      const fetchSpy = vi
        .spyOn(globalThis, 'fetch')
        .mockResolvedValue(jsonResponse({ url: 'https://idp.example.com/login', state: 'state' }))
      render(<SSOAuth protocol={protocol} />)

      await clickSSOButton()

      await waitFor(() =>
        expect(mocks.assign).toHaveBeenCalledWith('https://idp.example.com/login'),
      )
      const requestUrl = new URL((fetchSpy.mock.calls[0]![0] as Request).url)
      expect(requestUrl.pathname).toContain(`/enterprise/sso/${protocol}/login`)
      expect(requestUrl.searchParams.get('invite_token')).toBe('a+b/c=d&next=/apps')
    },
  )

  it.each(['saml', 'oidc', 'oauth2'] as const)(
    'should show an error and re-enable the button when the %s request fails',
    async (protocol) => {
      vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
      render(<SSOAuth protocol={protocol} />)

      const button = await clickSSOButton()

      await waitFor(() => expect(mocks.toastError).toHaveBeenCalledWith('login.error.ssoFailed'))
      expect(mocks.toastError).toHaveBeenCalledTimes(1)
      expect(button).toBeEnabled()
      expect(mocks.assign).not.toHaveBeenCalled()
    },
  )

  it('should show an error when the server responds without a JSON error message', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response('<html>Bad Gateway</html>', {
        status: 502,
        headers: { 'Content-Type': 'text/html' },
      }),
    )
    render(<SSOAuth protocol="saml" />)

    const button = await clickSSOButton()

    await waitFor(() => expect(button).toBeEnabled())
    expect(mocks.toastError).toHaveBeenCalledTimes(1)
    expect(mocks.toastError).toHaveBeenCalledWith('login.error.ssoFailed')
  })

  it('should only show the server message when the error response carries one', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      jsonResponse({ message: 'SSO provider unavailable' }, 500),
    )
    render(<SSOAuth protocol="saml" />)

    const button = await clickSSOButton()

    await waitFor(() => expect(button).toBeEnabled())
    expect(mocks.toastError).toHaveBeenCalledTimes(1)
    expect(mocks.toastError).toHaveBeenCalledWith('SSO provider unavailable')
  })
})
