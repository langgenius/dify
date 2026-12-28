import { zSsoProtocol } from '@dify/contracts/api/console/system-features/zod.gen'
import { render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import SSOAuth from '../sso-auth'

const navigation = createTestNavigation({ url: '/webapp-signin' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const serviceMocks = vi.hoisted(() => ({
  fetchMembersOAuth2SSOUrl: vi.fn(),
  fetchMembersOIDCSSOUrl: vi.fn(),
  fetchMembersSAMLSSOUrl: vi.fn(),
}))

vi.mock('@/service/share', () => serviceMocks)

describe('SSOAuth redirect security', () => {
  beforeEach(() => {
    vi.spyOn(window.location, 'assign').mockImplementation(() => {})
    Object.values(serviceMocks).forEach((mock) => mock.mockReset())
    navigation.navigate(
      `?${new URLSearchParams({
        redirect_url: 'https://evil.example/chatbot/evil-app',
      })}`,
    )
  })

  it('should use the login fallback without calling SSO when the redirect target is external', async () => {
    const user = userEvent.setup()
    render(<SSOAuth protocol={zSsoProtocol.enum.saml} />)

    await user.click(screen.getByRole('button', { name: 'login.withSSO' }))

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(serviceMocks.fetchMembersSAMLSSOUrl).not.toHaveBeenCalled()
    expect(serviceMocks.fetchMembersOIDCSSOUrl).not.toHaveBeenCalled()
    expect(serviceMocks.fetchMembersOAuth2SSOUrl).not.toHaveBeenCalled()
  })

  it.each([
    [zSsoProtocol.enum.saml, serviceMocks.fetchMembersSAMLSSOUrl],
    [zSsoProtocol.enum.oidc, serviceMocks.fetchMembersOIDCSSOUrl],
    [zSsoProtocol.enum.oauth2, serviceMocks.fetchMembersOAuth2SSOUrl],
  ])('should send the sanitized redirect target to %s SSO', async (protocol, serviceMock) => {
    const user = userEvent.setup()
    navigation.navigate(
      `?${new URLSearchParams({
        redirect_url: encodeURIComponent('/chatbot/share-app?foo=bar'),
      })}`,
    )
    serviceMock.mockResolvedValue({ url: 'https://idp.example/authorize' })
    render(<SSOAuth protocol={protocol} />)

    await user.click(screen.getByRole('button', { name: 'login.withSSO' }))

    await waitFor(() => {
      expect(serviceMock).toHaveBeenCalledWith('share-app', '/chatbot/share-app?foo=bar')
    })
    expect(window.location.assign).toHaveBeenCalledWith('https://idp.example/authorize')
  })
})
