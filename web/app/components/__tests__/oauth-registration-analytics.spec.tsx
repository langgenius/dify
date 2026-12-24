import type { ReactNode } from 'react'
import { act, render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import Cookies from 'js-cookie'
import { useQueryState } from 'nuqs'
import { NuqsAdapter } from 'nuqs/adapters/react-router/v8'
import { StrictMode, useEffect } from 'react'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vite-plus/test'
import { OAuthRegistrationAnalytics } from '@/app/components/oauth-registration-analytics'
import { createBrowserRouterWrapper } from '@/test/browser-router'

const { mockConsent, mockRememberRegistrationSuccess, mockSendGAEvent } = vi.hoisted(() => ({
  mockConsent: { value: 'granted' },
  mockRememberRegistrationSuccess: vi.fn(),
  mockSendGAEvent: vi.fn(),
}))

vi.mock('@/utils/gtag', () => ({
  sendGAEvent: (...args: unknown[]) => mockSendGAEvent(...args),
}))

vi.mock('../base/analytics-consent/consent-store', () => ({
  useAnalyticsConsent: () => mockConsent.value,
}))

vi.mock('../base/amplitude/registration-tracking', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../base/amplitude/registration-tracking')>()),
  rememberRegistrationSuccess: (...args: unknown[]) => mockRememberRegistrationSuccess(...args),
}))

let url = '/signin'

const setSearchParams = (searchParams = '') => {
  url = `/signin${searchParams ? `?${searchParams}` : ''}`
}

const render = (ui: ReactNode) => {
  const { router, wrapper } = createBrowserRouterWrapper(url)
  return { ...renderWithoutRouter(ui, { wrapper }), router }
}

describe('OAuthRegistrationAnalytics', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.sessionStorage.removeItem('oauth_registration_ga_sent')
    mockConsent.value = 'granted'
    mockRememberRegistrationSuccess.mockReturnValue(true)
    Cookies.remove('utm_info')
    vi.spyOn(console, 'error').mockImplementation(() => {})
    setSearchParams()
  })
  afterEach(() => {
    Cookies.remove('utm_info')
    window.sessionStorage.removeItem('oauth_registration_ga_sent')
    vi.restoreAllMocks()
  })

  it('queues the Amplitude marker while consent is unknown and cleans the URL after persist', async () => {
    mockConsent.value = 'unknown'
    Cookies.set('utm_info', JSON.stringify({ utm_source: 'linkedin', slug: 'agent-launch' }))
    setSearchParams('oauth_new_user=true&source=signin')

    const { router } = render(<OAuthRegistrationAnalytics />)

    await waitFor(() => {
      expect(mockRememberRegistrationSuccess).toHaveBeenCalledWith({
        method: 'oauth',
        utmInfo: { utm_source: 'linkedin', slug: 'agent-launch' },
      })
    })
    expect(mockSendGAEvent).toHaveBeenCalledTimes(1)
    expect(Cookies.get('utm_info')).toBeUndefined()
    await waitFor(() => expect(window.location.search).toBe('?source=signin'))
    expect(router.state.location.search).toBe('?source=signin')
  })

  it('keeps the recoverable OAuth signal when marker persistence fails', () => {
    Cookies.set('utm_info', JSON.stringify({ utm_source: 'linkedin' }))
    setSearchParams('oauth_new_user=true&source=signin')
    mockRememberRegistrationSuccess.mockReturnValue(false)

    render(<OAuthRegistrationAnalytics />)

    expect(mockRememberRegistrationSuccess).toHaveBeenCalledTimes(1)
    expect(window.location.search).toBe('?oauth_new_user=true&source=signin')
    expect(Cookies.get('utm_info')).toBeTruthy()
  })

  it('keeps the OAuth marker while consent is unknown, then cleans without a second Amplitude queue on denial', async () => {
    mockConsent.value = 'unknown'
    Cookies.set('utm_info', JSON.stringify({ utm_source: 'blog' }))
    setSearchParams('oauth_new_user=true')

    const { rerender } = render(<OAuthRegistrationAnalytics />)

    await waitFor(() => expect(mockRememberRegistrationSuccess).toHaveBeenCalledTimes(1))
    expect(mockSendGAEvent).toHaveBeenCalledTimes(1)

    mockConsent.value = 'denied'
    rerender(<OAuthRegistrationAnalytics />)

    await waitFor(() => expect(window.location.search).toBe(''))
    expect(mockRememberRegistrationSuccess).toHaveBeenCalledTimes(1)
    expect(mockSendGAEvent).toHaveBeenCalledTimes(1)
    expect(Cookies.get('utm_info')).toBeUndefined()
  })

  it('does not stop the redirect of a landing page to a page that is still loading', async () => {
    const originalUrl = window.location.href
    window.history.replaceState(null, '', '/tools?oauth_new_user=true')
    const router = createBrowserRouter([
      {
        path: '/tools',
        element: (
          <>
            <OAuthRegistrationAnalytics />
            <Navigate to="/integrations" replace />
          </>
        ),
      },
      {
        path: '/integrations',
        loader: () => new Promise((resolve) => setTimeout(() => resolve(null), 20)),
        element: <main>Integrations</main>,
      },
    ])
    onTestFinished(() => {
      router.dispose()
      window.history.replaceState(null, '', originalUrl)
    })

    renderWithoutRouter(<RouterProvider router={router} />)

    expect(await screen.findByRole('main')).toHaveTextContent('Integrations')
    expect(window.location.search).toBe('')
    expect(mockSendGAEvent).toHaveBeenCalledTimes(1)
  })

  it('keeps the hash and a filter chosen while consent was still unknown', async () => {
    mockConsent.value = 'unknown'
    mockRememberRegistrationSuccess.mockReturnValue(false)
    setSearchParams('oauth_new_user=true&source=signin#section')
    let chooseFilter!: (value: string) => Promise<URLSearchParams>
    function Filter() {
      const [filter, setFilter] = useQueryState('filter')
      chooseFilter = setFilter
      return <output>{filter}</output>
    }
    const content = () => (
      <>
        <OAuthRegistrationAnalytics />
        <Filter />
      </>
    )
    const { rerender } = render(content())
    await act(() => chooseFilter('failed'))
    await waitFor(() =>
      expect(window.location.search).toBe('?oauth_new_user=true&source=signin&filter=failed'),
    )

    mockConsent.value = 'denied'
    rerender(content())

    await waitFor(() => expect(window.location.search).toBe('?source=signin&filter=failed'))
    expect(window.location.hash).toBe('#section')
  })

  it('keeps a param that the page removes on mount out of the URL when the route has a loader', async () => {
    function PaymentResult() {
      const [payment, setPayment] = useQueryState('payment')
      useEffect(() => {
        void setPayment(null)
      }, [setPayment])
      return <output>{payment}</output>
    }
    const originalUrl = window.location.href
    window.history.replaceState(null, '', '/apps?payment=cancelled&oauth_new_user=false')
    const loader = vi.fn(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5))
      return null
    })
    const router = createBrowserRouter([
      {
        path: '/apps',
        loader,
        HydrateFallback: () => null,
        element: (
          <NuqsAdapter>
            <OAuthRegistrationAnalytics />
            <PaymentResult />
          </NuqsAdapter>
        ),
      },
    ])
    onTestFinished(() => {
      router.dispose()
      window.history.replaceState(null, '', originalUrl)
    })

    renderWithoutRouter(<RouterProvider router={router} />)
    await waitFor(() => expect(window.location.search).not.toContain('oauth_new_user'))
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)))

    expect(window.location.search).toBe('')
    expect(loader).toHaveBeenCalledOnce()
  })

  it('queues immediately with pre-granted consent and keeps only allowlisted UTM fields', async () => {
    Cookies.set(
      'utm_info',
      JSON.stringify({
        utm_source: 'linkedin',
        slug: 'agent-launch',
        arbitrary: 'discard-me',
        utm_term: { nested: true },
      }),
    )
    setSearchParams('oauth_new_user=true&source=signin')

    render(<OAuthRegistrationAnalytics />)

    await waitFor(() => {
      expect(mockRememberRegistrationSuccess).toHaveBeenCalledWith({
        method: 'oauth',
        utmInfo: { utm_source: 'linkedin', slug: 'agent-launch' },
      })
    })
    expect(mockSendGAEvent).toHaveBeenCalledWith('user_registration_success_with_utm', {
      method: 'oauth',
      entry_mode: 'console',
      utm_source: 'linkedin',
      slug: 'agent-launch',
    })
    expect(Cookies.get('utm_info')).toBeUndefined()
    await waitFor(() => expect(window.location.search).toBe('?source=signin'))
  })

  it('reads marketplace utm_source from the landing URL when the utm cookie is missing', async () => {
    setSearchParams('oauth_new_user=true&utm_source=dify_marketplace&client_id=marketplace')

    render(<OAuthRegistrationAnalytics />)

    await waitFor(() => {
      expect(mockRememberRegistrationSuccess).toHaveBeenCalledWith({
        method: 'oauth',
        utmInfo: { utm_source: 'dify_marketplace' },
      })
    })
    expect(mockSendGAEvent).toHaveBeenCalledWith('user_registration_success_with_utm', {
      method: 'oauth',
      entry_mode: 'console',
      utm_source: 'dify_marketplace',
    })
    await waitFor(() =>
      expect(window.location.search).toBe('?utm_source=dify_marketplace&client_id=marketplace'),
    )
  })

  it('lets the current URL overwrite a stale utm cookie so marketplace last-touch wins', async () => {
    Cookies.set('utm_info', JSON.stringify({ utm_source: 'linkedin', slug: 'old-campaign' }))
    setSearchParams('oauth_new_user=true&utm_source=dify_marketplace')

    render(<OAuthRegistrationAnalytics />)

    await waitFor(() => {
      expect(mockRememberRegistrationSuccess).toHaveBeenCalledWith({
        method: 'oauth',
        utmInfo: { utm_source: 'dify_marketplace', slug: 'old-campaign' },
      })
    })
  })

  it('uses the base event and cleans up when the UTM cookie is malformed', async () => {
    Cookies.set('utm_info', '{invalid-json')
    setSearchParams('oauth_new_user=true')

    render(<OAuthRegistrationAnalytics />)

    await waitFor(() => {
      expect(mockRememberRegistrationSuccess).toHaveBeenCalledWith({
        method: 'oauth',
        utmInfo: null,
      })
    })
    expect(mockSendGAEvent).toHaveBeenCalledWith('user_registration_success', {
      method: 'oauth',
      entry_mode: 'console',
    })
    expect(console.error).toHaveBeenCalled()
    expect(Cookies.get('utm_info')).toBeUndefined()
  })

  it('cleans a false OAuth marker immediately without tracking or clearing utm_info', async () => {
    mockConsent.value = 'unknown'
    Cookies.set('utm_info', JSON.stringify({ utm_source: 'blog' }))
    setSearchParams('oauth_new_user=false')

    render(<OAuthRegistrationAnalytics />)

    await waitFor(() => expect(window.location.search).toBe(''))
    expect(mockRememberRegistrationSuccess).not.toHaveBeenCalled()
    expect(mockSendGAEvent).not.toHaveBeenCalled()
    expect(Cookies.get('utm_info')).toBe(JSON.stringify({ utm_source: 'blog' }))
  })

  it('tracks GA and Amplitude once across StrictMode effects and rerenders', async () => {
    setSearchParams('oauth_new_user=true')

    const { rerender } = render(
      <StrictMode>
        <OAuthRegistrationAnalytics />
      </StrictMode>,
    )

    rerender(
      <StrictMode>
        <OAuthRegistrationAnalytics />
      </StrictMode>,
    )

    await waitFor(() => expect(mockRememberRegistrationSuccess).toHaveBeenCalledTimes(1))
    expect(mockSendGAEvent).toHaveBeenCalledTimes(1)
  })

  it('tracks GA once across a reload that still carries the marker', async () => {
    mockConsent.value = 'unknown'
    mockRememberRegistrationSuccess.mockReturnValue(false)
    setSearchParams('oauth_new_user=true')

    const firstRender = render(<OAuthRegistrationAnalytics />)
    await waitFor(() => expect(mockRememberRegistrationSuccess).toHaveBeenCalledTimes(1))
    firstRender.unmount()
    render(<OAuthRegistrationAnalytics />)

    await waitFor(() => expect(mockRememberRegistrationSuccess).toHaveBeenCalledTimes(2))
    expect(mockSendGAEvent).toHaveBeenCalledTimes(1)
  })

  it('treats analytics-disabled consent as terminal and cleans without Amplitude', async () => {
    mockConsent.value = 'disabled'
    Cookies.set('utm_info', JSON.stringify({ utm_source: 'blog' }))
    setSearchParams('oauth_new_user=true')

    render(<OAuthRegistrationAnalytics />)

    await waitFor(() => expect(window.location.search).toBe(''))
    expect(mockRememberRegistrationSuccess).not.toHaveBeenCalled()
    expect(Cookies.get('utm_info')).toBeUndefined()
  })

  it('does nothing without the OAuth registration query marker', () => {
    render(<OAuthRegistrationAnalytics />)

    expect(mockRememberRegistrationSuccess).not.toHaveBeenCalled()
    expect(mockSendGAEvent).not.toHaveBeenCalled()
  })

  it('clears an abandoned flow guard so a later OAuth registration can emit GA', () => {
    window.sessionStorage.setItem('oauth_registration_ga_sent', 'true')
    const abandonedFlow = render(<OAuthRegistrationAnalytics />)
    abandonedFlow.unmount()

    setSearchParams('oauth_new_user=true')
    render(<OAuthRegistrationAnalytics />)

    expect(mockSendGAEvent).toHaveBeenCalledTimes(1)
  })
})
