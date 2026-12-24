import { zSsoProtocol } from '@dify/contracts/api/console/system-features/zod.gen'
import { screen, waitFor } from '@testing-library/react'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import ExternalMemberSSOAuth from '../external-member-sso-auth'

const navigation = createTestNavigation({ url: '/webapp-signin' })
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const serviceMocks = vi.hoisted(() => ({
  fetchWebOAuth2SSOUrl: vi.fn(),
  fetchWebOIDCSSOUrl: vi.fn(),
  fetchWebSAMLSSOUrl: vi.fn(),
}))

vi.mock('@/service/share', () => serviceMocks)

describe('ExternalMemberSSOAuth redirect security', () => {
  beforeEach(() => {
    vi.spyOn(window.location, 'assign').mockImplementation(() => {})
    Object.values(serviceMocks).forEach((mock) => mock.mockReset())
    navigation.navigate(
      `?${new URLSearchParams({
        redirect_url: 'https://evil.example/chatbot/evil-app',
      })}`,
    )
  })

  it('should show unavailable without starting SSO when the protocol is not configured', () => {
    renderWithConsoleQuery(<ExternalMemberSSOAuth />, {
      systemFeatures: { webapp_auth: { sso_config: { protocol: null } } },
    })

    expect(screen.getByText('sso protocol is invalid.')).toBeInTheDocument()
    expect(serviceMocks.fetchWebSAMLSSOUrl).not.toHaveBeenCalled()
    expect(serviceMocks.fetchWebOIDCSSOUrl).not.toHaveBeenCalled()
    expect(serviceMocks.fetchWebOAuth2SSOUrl).not.toHaveBeenCalled()
  })

  it('should use the login fallback without calling SSO when the redirect target is external', async () => {
    renderWithConsoleQuery(<ExternalMemberSSOAuth />, {
      systemFeatures: {
        webapp_auth: { sso_config: { protocol: zSsoProtocol.enum.saml } },
      },
    })

    await waitFor(() => {
      expect(navigation.router.replace).toHaveBeenCalledWith('/')
    })
    expect(serviceMocks.fetchWebSAMLSSOUrl).not.toHaveBeenCalled()
    expect(serviceMocks.fetchWebOIDCSSOUrl).not.toHaveBeenCalled()
    expect(serviceMocks.fetchWebOAuth2SSOUrl).not.toHaveBeenCalled()
  })

  it.each([
    [zSsoProtocol.enum.saml, serviceMocks.fetchWebSAMLSSOUrl],
    [zSsoProtocol.enum.oidc, serviceMocks.fetchWebOIDCSSOUrl],
    [zSsoProtocol.enum.oauth2, serviceMocks.fetchWebOAuth2SSOUrl],
  ])('should send the sanitized redirect target to %s SSO', async (protocol, serviceMock) => {
    navigation.navigate(
      `?${new URLSearchParams({
        redirect_url: encodeURIComponent('/chatbot/share-app?foo=bar'),
      })}`,
    )
    serviceMock.mockResolvedValue({ url: 'https://idp.example/authorize' })

    renderWithConsoleQuery(<ExternalMemberSSOAuth />, {
      systemFeatures: { webapp_auth: { sso_config: { protocol } } },
    })

    await waitFor(() => {
      expect(serviceMock).toHaveBeenCalledWith('share-app', '/chatbot/share-app?foo=bar')
      expect(window.location.assign).toHaveBeenCalledWith('https://idp.example/authorize')
    })
  })
})
