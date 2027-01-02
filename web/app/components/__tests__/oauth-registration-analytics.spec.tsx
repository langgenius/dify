import type { RouteObject } from 'react-router'
import { act, render, screen, waitFor } from '@testing-library/react'
import Cookies from 'js-cookie'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router'
import {
  discardRegistrationSessionState,
  REGISTRATION_SUCCESS_STORAGE_KEY,
} from '@/app/components/base/amplitude/registration-session-state'
import { setAnalyticsConsent } from '@/app/components/base/analytics-consent/consent-store'
import { OAuthRegistrationAnalytics } from '@/app/components/oauth-registration-analytics'
import { reportOAuthRegistration } from '@/app/components/oauth-registration-attribution'
import { captureOAuthRegistrationSignal } from '@/app/oauth-registration-signal'

const sendGAEvent = vi.hoisted(() => vi.fn())
vi.mock('@/utils/gtag', () => ({ sendGAEvent }))

const page = (content = 'Page') => (
  <>
    <OAuthRegistrationAnalytics />
    <main>{content}</main>
  </>
)

/** Opens `url` the way the app starts after the OAuth callback. */
async function land(
  url: string,
  {
    basename,
    routes = [{ path: '*', element: page() }],
    loader,
  }: { basename?: string; routes?: RouteObject[]; loader?: () => null } = {},
) {
  window.history.replaceState(null, '', url)
  captureOAuthRegistrationSignal()
  const router = createBrowserRouter([{ loader, HydrateFallback: () => null, children: routes }], {
    basename,
  })
  onTestFinished(() => router.dispose())
  render(<RouterProvider router={router} />, { reactStrictMode: true })
  await screen.findByRole('main')
  return router
}

const currentUrl = () => window.location.pathname + window.location.search + window.location.hash
const storedRegistration = () =>
  JSON.parse(window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY) ?? 'null')

beforeEach(() => {
  sendGAEvent.mockReset()
  setAnalyticsConsent('unknown')
})
afterEach(() => {
  Cookies.remove('utm_info')
  discardRegistrationSessionState()
  setAnalyticsConsent('unknown')
  window.history.replaceState(null, '', '/')
})

it('reports a new account once and keeps the rest of the URL', async () => {
  Cookies.set('utm_info', JSON.stringify({ utm_source: 'linkedin', slug: 'agent-launch', x: 'y' }))
  const entries = window.history.length

  const router = await land('/apps?oauth_new_user=true&source=signin#section')

  expect(currentUrl()).toBe('/apps?source=signin#section')
  expect(router.state.location.search).toBe('?source=signin')
  expect(window.history.length).toBe(entries)
  expect(sendGAEvent).toHaveBeenCalledExactlyOnceWith('user_registration_success_with_utm', {
    method: 'oauth',
    entry_mode: 'console',
    utm_source: 'linkedin',
    slug: 'agent-launch',
  })
  expect(storedRegistration()).toMatchObject({
    method: 'oauth',
    attribution: { utm_source: 'linkedin', slug: 'agent-launch' },
  })
  expect(Cookies.get('utm_info')).toBeUndefined()
})

it('never shows the marker to the page and runs the loaders once', async () => {
  const loader = vi.fn(() => null)
  const queries: string[] = []
  function Page() {
    queries.push(window.location.search)
    return page()
  }

  await land('/apps?oauth_new_user=true&payment=cancelled', {
    loader,
    routes: [{ path: '*', Component: Page }],
  })

  expect(new Set(queries)).toEqual(new Set(['?payment=cancelled']))
  expect(loader).toHaveBeenCalledOnce()
})

it('prefers the attribution of the landing URL over the cookie', async () => {
  Cookies.set('utm_info', JSON.stringify({ utm_source: 'linkedin', slug: 'old-campaign' }))

  await land('/apps?oauth_new_user=true&utm_source=dify_marketplace')

  expect(storedRegistration().attribution).toEqual({
    utm_source: 'dify_marketplace',
    slug: 'old-campaign',
  })
  expect(currentUrl()).toBe('/apps?utm_source=dify_marketplace')
})

it('reports without attribution when the cookie is malformed', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  onTestFinished(() => {
    vi.restoreAllMocks()
  })
  Cookies.set('utm_info', '{invalid-json')

  await land('/apps?oauth_new_user=true')

  expect(sendGAEvent).toHaveBeenCalledExactlyOnceWith('user_registration_success', {
    method: 'oauth',
    entry_mode: 'console',
  })
  expect(Cookies.get('utm_info')).toBeUndefined()
})

it('drops the marker of a returning user without reporting', async () => {
  Cookies.set('utm_info', JSON.stringify({ utm_source: 'blog' }))

  await land('/apps?oauth_new_user=false')

  expect(currentUrl()).toBe('/apps')
  expect(sendGAEvent).not.toHaveBeenCalled()
  expect(storedRegistration()).toBeNull()
  expect(Cookies.get('utm_info')).toBe(JSON.stringify({ utm_source: 'blog' }))
})

it.each(['denied', 'disabled'] as const)(
  'stores nothing for Amplitude when consent is %s',
  async (consent) => {
    setAnalyticsConsent(consent)

    await land('/apps?oauth_new_user=true')

    expect(currentUrl()).toBe('/apps')
    // Google applies its own consent mode to the event.
    expect(sendGAEvent).toHaveBeenCalledOnce()
    expect(storedRegistration()).toBeNull()
  },
)

it('reports on the page that a landing page redirects to', async () => {
  await land('/old?oauth_new_user=true', {
    routes: [
      { path: '/old', element: <Navigate to="/new" replace /> },
      { path: '/new', element: page('New') },
    ],
  })

  expect(screen.getByRole('main')).toHaveTextContent('New')
  expect(currentUrl()).toBe('/new')
  expect(sendGAEvent).toHaveBeenCalledOnce()
})

it('stays below the base path', async () => {
  await land('/console/apps?oauth_new_user=true&tab=all', { basename: '/console' })

  expect(currentUrl()).toBe('/console/apps?tab=all')
  expect(sendGAEvent).toHaveBeenCalledOnce()
})

it('does not report again when the reader moves on', async () => {
  const router = await land('/apps?oauth_new_user=true', {
    routes: [
      { path: '/apps', element: page('Apps') },
      { path: '/agents', element: page('Agents') },
    ],
  })

  await act(() => router.navigate('/agents'))

  await waitFor(() => expect(screen.getByRole('main')).toHaveTextContent('Agents'))
  expect(sendGAEvent).toHaveBeenCalledOnce()
})

it('still reports when the document reloads before the page is on screen', async () => {
  window.history.replaceState(null, '', '/apps?oauth_new_user=true&utm_source=blog')
  // A module instance of its own, like the document that goes away.
  vi.resetModules()
  const previousDocument = await import('@/app/oauth-registration-signal')
  previousDocument.captureOAuthRegistrationSignal()

  await land(currentUrl())

  expect(sendGAEvent).toHaveBeenCalledExactlyOnceWith('user_registration_success_with_utm', {
    method: 'oauth',
    entry_mode: 'console',
    utm_source: 'blog',
  })
})

it('forgets an unreported account when a returning user signs in', async () => {
  window.history.replaceState(null, '', '/device?oauth_new_user=true')
  captureOAuthRegistrationSignal()

  await land('/apps?oauth_new_user=false')

  expect(sendGAEvent).not.toHaveBeenCalled()
})

it('leaves an account created by an end-user sign-in to that sign-in', async () => {
  window.history.replaceState(null, '', '/signin?is_end_user=1&oauth_new_user=true')
  captureOAuthRegistrationSignal()

  await land('/apps')
  expect(sendGAEvent).not.toHaveBeenCalled()

  reportOAuthRegistration('end_user')
  expect(sendGAEvent).toHaveBeenCalledExactlyOnceWith('user_registration_success', {
    method: 'oauth',
    entry_mode: 'end_user',
  })
})
