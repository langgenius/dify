import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { storeOAuthRegistrationSignal } from '@/app/components/base/amplitude/registration-session-state'
import * as registrationTracking from '@/app/components/base/amplitude/registration-tracking'
import * as amplitudeUtils from '@/app/components/base/amplitude/utils'
import { createHttpError } from '@/service/http-error'
import { seedSystemFeatures } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import OAuthAuthorizeLayout from '../layout'
import OAuthAuthorize from '../page'

const navigation = createTestNavigation({ url: '/account/oauth/authorize' })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const mocks = vi.hoisted(() => ({
  profileLoggedIn: true,
  logoutError: false,
  replaceDocument: vi.fn(),
  request: vi.fn(),
}))

vi.mock('@/service/base', () => ({
  request: async (url: string, ...args: unknown[]) => {
    if (url.endsWith('/account/profile')) {
      if (!mocks.profileLoggedIn) throw createHttpError(new Response(null, { status: 401 }))
      return jsonResponse({
        avatar_url: null,
        email: 'user@example.com',
        name: 'Test User',
      })
    }
    return mocks.request(url, ...args)
  },
  post: vi.fn(),
}))

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: {
      mutations: { retry: false },
      queries: { retry: false },
    },
  })
  seedSystemFeatures(queryClient)

  return render(
    <QueryClientProvider client={queryClient}>
      <OAuthAuthorizeLayout>
        <OAuthAuthorize />
      </OAuthAuthorizeLayout>
    </QueryClientProvider>,
  )
}

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'content-type': 'application/json' },
  })
}

function findRequest(path: string) {
  return mocks.request.mock.calls.find(([url]) => String(url).endsWith(path))
}

function mockProviderResponses({ autoAuthorize }: { autoAuthorize: boolean }) {
  mocks.request.mockImplementation(async (url: string) => {
    if (url.endsWith('/logout')) {
      if (mocks.logoutError) throw new Error('Logout failed')
      return jsonResponse({ result: 'success' })
    }
    if (url.endsWith('/oauth/provider/authorize')) return jsonResponse({ code: 'oauth-code' })
    if (url.endsWith('/oauth/provider')) {
      return jsonResponse({
        app_icon: '',
        app_label: { en_US: 'Test OAuth App' },
        auto_authorize: autoAuthorize,
        scope: '',
      })
    }
    throw new Error(`Unexpected request: ${url}`)
  })
}

function countRequests(path: string) {
  return mocks.request.mock.calls.filter(([url]) => String(url).endsWith(path)).length
}

describe('OAuthAuthorize', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.profileLoggedIn = true
    mocks.logoutError = false
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'client-1',
        redirect_uri: 'https://client.example.com/callback',
        state: 'state-1',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: false })
    vi.stubGlobal('location', {
      href: 'https://dify.test/account/oauth/authorize',
      origin: 'https://dify.test',
      replace: mocks.replaceDocument,
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('replaces the document when switching accounts and preserves the authorize URL', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByRole('button', { name: 'oauth.switchAccount' }))
    await waitFor(() =>
      expect(mocks.replaceDocument).toHaveBeenCalledExactlyOnceWith(
        `/signin?redirect_url=${encodeURIComponent(`https://dify.test${navigation.url()}`)}`,
      ),
    )
    expect(findRequest('/logout')).toBeDefined()
    expect(navigation.router.push).not.toHaveBeenCalled()
  })

  it('stays on the authorization page if switching accounts cannot log out', async () => {
    const user = userEvent.setup()
    mocks.logoutError = true
    const error = vi.spyOn(console, 'error').mockImplementation(() => {})
    renderPage()
    await user.click(await screen.findByRole('button', { name: 'oauth.switchAccount' }))
    await waitFor(() => expect(error).toHaveBeenCalled())
    expect(mocks.replaceDocument).not.toHaveBeenCalled()
    expect(navigation.router.push).not.toHaveBeenCalled()
  })

  it('authorizes the displayed app and redirects with the returned code and state', async () => {
    const user = userEvent.setup()
    renderPage()

    await screen.findByRole('button', { name: /continue/i })
    expect(document.title).toBe('oauth.connect Test OAuth App - Dify')
    const providerRequest = findRequest('/oauth/provider')
    const providerTransportRequest = providerRequest?.[2]?.request as Request
    await expect(providerTransportRequest.clone().json()).resolves.toEqual({
      client_id: 'client-1',
      redirect_uri: 'https://client.example.com/callback',
    })

    expect(findRequest('/oauth/provider/authorize')).toBeUndefined()
    await user.click(screen.getByRole('button', { name: /continue/i }))

    await waitFor(() => expect(findRequest('/oauth/provider/authorize')).toBeDefined())
    const authorizeRequest = findRequest('/oauth/provider/authorize')
    const transportRequest = authorizeRequest?.[2]?.request as Request
    await expect(transportRequest.clone().json()).resolves.toEqual({ client_id: 'client-1' })
    await waitFor(() =>
      expect(globalThis.location.href).toBe(
        'https://client.example.com/callback?code=oauth-code&state=state-1',
      ),
    )
  })

  it('preserves an encoded redirect URI when requesting the OAuth app', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'client-1',
        redirect_uri: 'https://client.example.com/callback?next=%2Fplugins',
        state: 'state-1',
      })}`,
    )

    renderPage()

    await screen.findByRole('button', { name: /continue/i })
    const providerRequest = findRequest('/oauth/provider')
    const providerTransportRequest = providerRequest?.[2]?.request as Request
    await expect(providerTransportRequest.clone().json()).resolves.toEqual({
      client_id: 'client-1',
      redirect_uri: 'https://client.example.com/callback?next=%2Fplugins',
    })
  })

  it('silently authorizes an app flagged with auto_authorize without rendering consent', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: true })

    renderPage()

    await waitFor(() =>
      expect(globalThis.location.href).toBe(
        'https://api.marketplace.example.com/api/v1/auth/callback/dify?code=oauth-code&state=marketplace-state',
      ),
    )
    expect(countRequests('/oauth/provider/authorize')).toBe(1)
    expect(screen.queryByRole('button', { name: /continue/i })).not.toBeInTheDocument()
  })

  it('reports a new account before it returns to marketplace', async () => {
    const gtag = vi.fn(() => countRequests('/oauth/provider/authorize'))
    vi.stubGlobal('gtag', gtag)
    storeOAuthRegistrationSignal('?client_id=marketplace-client&utm_source=dify_marketplace')
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
        utm_source: 'dify_marketplace',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: true })

    renderPage()

    await waitFor(() =>
      expect(globalThis.location.href).toBe(
        'https://api.marketplace.example.com/api/v1/auth/callback/dify?code=oauth-code&state=marketplace-state',
      ),
    )
    expect(gtag).toHaveBeenCalledExactlyOnceWith('event', 'user_registration_success_with_utm', {
      method: 'oauth',
      entry_mode: 'console',
      utm_source: 'dify_marketplace',
    })
    expect(gtag).toHaveReturnedWith(0)
  })

  it('redirects after a bounded wait when analytics flushing hangs', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
      })}`,
    )
    const authorizeDeferred = createDeferred<Response>()
    mocks.request.mockImplementation(async (url: string) => {
      if (url.endsWith('/oauth/provider/authorize')) return authorizeDeferred.promise
      if (url.endsWith('/oauth/provider')) {
        return jsonResponse({
          app_icon: '',
          app_label: { en_US: 'Test OAuth App' },
          auto_authorize: true,
          scope: '',
        })
      }
      throw new Error(`Unexpected request: ${url}`)
    })
    vi.spyOn(amplitudeUtils, 'flushEvents').mockReturnValue({
      promise: new Promise(() => {}),
    })

    renderPage()

    await waitFor(() => expect(findRequest('/oauth/provider/authorize')).toBeDefined())
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await act(async () => {
        authorizeDeferred.resolve(jsonResponse({ code: 'oauth-code' }))
      })
      expect(globalThis.location.href).toBe('https://dify.test/account/oauth/authorize')
      await act(async () => {
        await vi.advanceTimersByTimeAsync(499)
      })
      expect(globalThis.location.href).toBe('https://dify.test/account/oauth/authorize')
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1)
      })
      expect(globalThis.location.href).toBe(
        'https://api.marketplace.example.com/api/v1/auth/callback/dify?code=oauth-code&state=marketplace-state',
      )
    } finally {
      vi.useRealTimers()
    }
  })

  it('still redirects to the callback URL when analytics flushing throws or rejects', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: true })
    vi.spyOn(registrationTracking, 'flushRegistrationSuccess').mockImplementationOnce(() =>
      Promise.reject(new Error('registration flush failed')),
    )
    vi.spyOn(amplitudeUtils, 'flushEvents').mockImplementationOnce(() => {
      throw new Error('analytics flush failed')
    })

    renderPage()

    await waitFor(() =>
      expect(globalThis.location.href).toBe(
        'https://api.marketplace.example.com/api/v1/auth/callback/dify?code=oauth-code&state=marketplace-state',
      ),
    )
    expect(screen.queryByRole('button', { name: /continue/i })).not.toBeInTheDocument()
  })

  it('still redirects when flushEvents returns a rejected promise', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: true })
    vi.spyOn(amplitudeUtils, 'flushEvents').mockImplementationOnce(() => ({
      promise: Promise.reject(new Error('network error')),
    }))

    renderPage()

    await waitFor(() =>
      expect(globalThis.location.href).toBe(
        'https://api.marketplace.example.com/api/v1/auth/callback/dify?code=oauth-code&state=marketplace-state',
      ),
    )
    expect(screen.queryByRole('button', { name: /continue/i })).not.toBeInTheDocument()
  })

  it('sends an anonymous user of an auto_authorize app to signin with the full authorize URL', async () => {
    mocks.profileLoggedIn = false
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: true })

    renderPage()

    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith(
        `/signin?redirect_url=${encodeURIComponent(
          'https://dify.test/account/oauth/authorize?client_id=marketplace-client&redirect_uri=https%3A%2F%2Fapi.marketplace.example.com%2Fapi%2Fv1%2Fauth%2Fcallback%2Fdify&response_type=code&state=marketplace-state',
        )}`,
      ),
    )
    expect(findRequest('/oauth/provider')).toBeDefined()
    expect(findRequest('/oauth/provider/authorize')).toBeUndefined()
  })

  it('keeps marketplace utm_source on the signin return URL', async () => {
    mocks.profileLoggedIn = false
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
        utm_source: 'dify_marketplace',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: true })

    renderPage()

    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith(
        `/signin?redirect_url=${encodeURIComponent(
          'https://dify.test/account/oauth/authorize?client_id=marketplace-client&redirect_uri=https%3A%2F%2Fapi.marketplace.example.com%2Fapi%2Fv1%2Fauth%2Fcallback%2Fdify&response_type=code&state=marketplace-state&utm_source=dify_marketplace',
        )}`,
      ),
    )
  })

  it('does not auto-authorize with incomplete OAuth parameters', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
      })}`,
    )
    mockProviderResponses({ autoAuthorize: true })

    renderPage()

    expect(await screen.findByText('oauth.error.invalidParams')).toBeInTheDocument()
    expect(findRequest('/oauth/provider')).toBeUndefined()
    expect(findRequest('/oauth/provider/authorize')).toBeUndefined()
  })

  it('retries app info loading and resumes auto-authorization', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
      })}`,
    )
    let providerAttempts = 0
    mocks.request.mockImplementation(async (url: string) => {
      if (url.endsWith('/oauth/provider/authorize')) return jsonResponse({ code: 'oauth-code' })
      if (url.endsWith('/oauth/provider')) {
        providerAttempts += 1
        if (providerAttempts === 1) throw new Error('Failed to load OAuth app')
        return jsonResponse({
          app_icon: '',
          app_label: { en_US: 'Test OAuth App' },
          auto_authorize: true,
          scope: '',
        })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByText('oauth.error.authAppInfoFetchFailed')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

    await waitFor(() => expect(findRequest('/oauth/provider/authorize')).toBeDefined())
    await waitFor(() =>
      expect(globalThis.location.href).toBe(
        'https://api.marketplace.example.com/api/v1/auth/callback/dify?code=oauth-code&state=marketplace-state',
      ),
    )
  })

  it('falls back to manual confirmation when silent authorization fails', async () => {
    navigation.navigate(
      `?${new URLSearchParams({
        client_id: 'marketplace-client',
        redirect_uri: 'https://api.marketplace.example.com/api/v1/auth/callback/dify',
        response_type: 'code',
        state: 'marketplace-state',
      })}`,
    )
    let authorizeAttempts = 0
    mocks.request.mockImplementation(async (url: string) => {
      if (url.endsWith('/oauth/provider/authorize')) {
        authorizeAttempts += 1
        if (authorizeAttempts === 1) throw new Error('Automatic authorization failed')
        return jsonResponse({ code: 'oauth-code' })
      }
      if (url.endsWith('/oauth/provider')) {
        return jsonResponse({
          app_icon: '',
          app_label: { en_US: 'Test OAuth App' },
          auto_authorize: true,
          scope: '',
        })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    const user = userEvent.setup()
    renderPage()

    const continueButton = await screen.findByRole('button', { name: /continue/i })
    await user.click(continueButton)

    await waitFor(() => expect(authorizeAttempts).toBe(2))
    await waitFor(() =>
      expect(globalThis.location.href).toBe(
        'https://api.marketplace.example.com/api/v1/auth/callback/dify?code=oauth-code&state=marketplace-state',
      ),
    )
  })

  it('renders an unknown OAuth scope without crashing', async () => {
    mocks.request.mockImplementation(async (url: string) => {
      if (url.endsWith('/oauth/provider')) {
        return jsonResponse({
          app_icon: '',
          app_label: { en_US: 'Test OAuth App' },
          scope: 'read:custom_profile',
        })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    renderPage()

    expect(await screen.findByText('read:custom_profile')).toBeInTheDocument()
  })

  it('supports OAuth app labels that use a hyphenated locale key', async () => {
    mocks.request.mockImplementation(async (url: string) => {
      if (url.endsWith('/oauth/provider')) {
        return jsonResponse({
          app_icon: '',
          app_label: { 'en-US': 'Hyphenated OAuth App' },
          scope: '',
        })
      }
      throw new Error(`Unexpected request: ${url}`)
    })

    renderPage()

    expect((await screen.findAllByText('Hyphenated OAuth App')).length).toBeGreaterThan(0)
  })
})
