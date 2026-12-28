import { render } from 'vitest-browser-react'
import {
  discardRegistrationSessionState,
  REGISTRATION_SUCCESS_STORAGE_KEY,
} from '@/app/components/base/amplitude/registration-session-state'
import { setAnalyticsConsent } from '@/app/components/base/analytics-consent/consent-store'
import { captureOAuthRegistrationSignal } from '@/app/oauth-registration-signal'
import { createBrowserRouterWrapper } from '@/test/browser-router'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import NormalForm from '../normal-form'

const analytics = vi.hoisted(() => ({
  ready: false,
  listeners: new Set<() => void>(),
  track: vi.fn(),
  flush: vi.fn(),
  sendGAEvent: vi.fn(),
}))
// Records the URL at the moment the page hands off, because the document leaves right after.
const redirect = vi.hoisted(() => vi.fn((_target: unknown) => window.location.search))

// boundary: prevents a full-page navigation away from the Browser Mode runner.
vi.mock('@/utils/login-redirect.client', () => ({ replaceLoginRedirect: redirect }))
// boundary: configures analytics without using a production key.
vi.mock(import('@/config'), async (importOriginal) => ({
  ...(await importOriginal()),
  AMPLITUDE_API_KEY: 'test-amplitude-key',
}))
// boundary: controls SDK readiness and acknowledges client calls without external requests.
vi.mock('@/app/components/base/amplitude/init', () => ({
  getAmplitudeClient: () => (analytics.ready ? analytics : undefined),
  getIsAmplitudeInitialized: () => analytics.ready,
  subscribeAmplitudeInitialization: (listener: () => void) => {
    analytics.listeners.add(listener)
    return () => analytics.listeners.delete(listener)
  },
}))
// boundary: captures outbound GA events without loading its script.
vi.mock('@/utils/gtag', () => ({ sendGAEvent: analytics.sendGAEvent }))
// boundary: selects a fixed locale for the sign-in form.
vi.mock('#i18n', () => ({ useLocale: () => 'en-US' }))

const webappUrl = 'https://apps.example/web'
const destination = '/my-apps?search=hello%20world#recent'

setupFakeApi({
  console: {
    login: { get: () => ({ logged_in: true, redirect_url: `${webappUrl}${destination}` }) },
  },
})

function initializeAmplitude() {
  analytics.ready = true
  analytics.listeners.forEach((listener) => listener())
}

async function renderOAuthReturn(newAccount: boolean) {
  const query = new URLSearchParams({
    is_end_user: '1',
    redirect_url: destination,
    oauth_new_user: String(newAccount),
  })
  // The app does this before it creates its router.
  window.history.replaceState(null, '', `/signin?${query}`)
  captureOAuthRegistrationSignal()
  const { wrapper: NavigationProvider } = createBrowserRouterWrapper(
    window.location.pathname + window.location.search,
  )
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    accountProfile: null,
    systemFeatures: {
      webapp_url: webappUrl,
      enable_email_code_login: true,
      enable_social_oauth_login: true,
    },
  })
  await render(
    <Wrapper>
      <NavigationProvider>
        <NormalForm />
      </NavigationProvider>
    </Wrapper>,
  )
}

function expectPortalRedirect() {
  expect(redirect).toHaveBeenCalledOnce()
  expect(redirect.mock.calls[0]?.[0]).toEqual({
    kind: 'absolute',
    href: `${webappUrl}${destination}`,
  })
  expect(new URLSearchParams(redirect.mock.results[0]?.value).has('oauth_new_user')).toBe(false)
}

beforeEach(() => {
  analytics.ready = false
  analytics.listeners.clear()
  analytics.track.mockReset().mockReturnValue({ promise: Promise.resolve({ code: 200 }) })
  analytics.flush.mockReset().mockReturnValue({ promise: Promise.resolve() })
  setAnalyticsConsent('granted')
})

afterEach(() => {
  vi.useRealTimers()
  discardRegistrationSessionState()
  setAnalyticsConsent('unknown')
})

it('sends a new registration outside the Console session before redirecting after SDK startup', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const acknowledgement = createDeferred<{ code: number }>()
  analytics.track.mockReturnValue({ promise: acknowledgement.promise })

  await renderOAuthReturn(true)
  await expect
    .poll(() => analytics.sendGAEvent.mock.calls)
    .toEqual([['user_registration_success', { method: 'oauth', entry_mode: 'end_user' }]])
  expect(analytics.track).not.toHaveBeenCalled()
  expect(redirect).not.toHaveBeenCalled()

  initializeAmplitude()
  await expect.poll(() => analytics.track).toHaveBeenCalledOnce()
  const [event, properties, eventOptions] = analytics.track.mock.calls[0]!
  expect(event).toBe('user_registration_success')
  expect(properties).toMatchObject({ method: 'oauth', entry_mode: 'end_user' })
  expect(eventOptions).toMatchObject({
    device_id: properties.registration_id,
    user_id: undefined,
    session_id: -1,
  })
  expect(redirect).not.toHaveBeenCalled()

  acknowledgement.resolve({ code: 200 })
  await expect.poll(() => redirect).toHaveBeenCalledOnce()
  expectPortalRedirect()
})

it('continues the handoff when the SDK never becomes ready', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  await renderOAuthReturn(true)
  await expect.poll(() => analytics.sendGAEvent).toHaveBeenCalledOnce()
  expect(redirect).not.toHaveBeenCalled()

  await vi.advanceTimersByTimeAsync(500)
  await expect.poll(() => redirect).toHaveBeenCalledOnce()
  expectPortalRedirect()
  initializeAmplitude()
  expect(analytics.track).not.toHaveBeenCalled()
})

it('continues the handoff when the registration acknowledgement is still pending', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  initializeAmplitude()
  const acknowledgement = createDeferred<{ code: number }>()
  analytics.track.mockReturnValue({ promise: acknowledgement.promise })

  await renderOAuthReturn(true)
  await expect.poll(() => analytics.track).toHaveBeenCalledOnce()
  expect(redirect).not.toHaveBeenCalled()

  await vi.advanceTimersByTimeAsync(500)
  await expect.poll(() => redirect).toHaveBeenCalledOnce()
  expectPortalRedirect()
  expect(window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY)).not.toBeNull()

  acknowledgement.resolve({ code: 200 })
  await expect
    .poll(() => window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY))
    .toBeNull()
  expect(redirect).toHaveBeenCalledOnce()
})

it('continues a returning user’s handoff without sending a registration', async () => {
  await renderOAuthReturn(false)
  await expect.poll(() => redirect).toHaveBeenCalledOnce()

  expectPortalRedirect()
  expect(analytics.sendGAEvent).not.toHaveBeenCalled()
  expect(analytics.track).not.toHaveBeenCalled()
  expect(window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY)).toBeNull()
})

it('continues a new user’s handoff without an Amplitude event when analytics is denied', async () => {
  setAnalyticsConsent('denied')
  initializeAmplitude()
  await renderOAuthReturn(true)
  await expect.poll(() => redirect).toHaveBeenCalledOnce()

  expectPortalRedirect()
  expect(analytics.track).not.toHaveBeenCalled()
  expect(window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY)).toBeNull()
})
