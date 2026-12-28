import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { REGISTRATION_SUCCESS_STORAGE_KEY } from '@/app/components/base/amplitude/registration-session-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

let queryClient: QueryClient

type ConfigState = {
  cookieYesSiteKey: string
  webAppCookieYesSiteKey: string
  isProd: boolean
  webPrefix: string | undefined
}

const { configState, mockBoundary } = vi.hoisted(() => ({
  configState: {
    cookieYesSiteKey: 'console-site-key',
    webAppCookieYesSiteKey: 'webapp-site-key',
    isProd: true,
    webPrefix: 'https://cloud.dify.ai',
  } as ConfigState,
  mockBoundary: vi.fn(),
}))

vi.mock('@/config', () => ({
  get COOKIEYES_SITE_KEY() {
    return configState.cookieYesSiteKey
  },
  get IS_PROD() {
    return configState.isProd
  },
  get WEB_PREFIX() {
    return configState.webPrefix
  },
  get WEBAPP_COOKIEYES_SITE_KEY() {
    return configState.webAppCookieYesSiteKey
  },
}))

vi.mock('../cloud-analytics-layout-boundary', () => ({
  CloudAnalyticsLayoutBoundary: (props: {
    cookieYesSiteKey: string
    nonce?: string
    webAppOnly?: boolean
    isEmbedded?: boolean
  }) => {
    mockBoundary(props)
    return null
  },
}))

function setLocationHost(host: string) {
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: new URL(`https://${host}/`),
  })
}

async function renderCloudAnalytics() {
  const { CloudAnalytics } = await import('../cloud-analytics')
  return render(
    <QueryClientProvider client={queryClient}>
      <CloudAnalytics />
    </QueryClientProvider>,
  )
}

describe('CloudAnalytics', () => {
  let previousRegistration: string | null
  const originalLocation = window.location

  beforeEach(() => {
    vi.clearAllMocks()
    vi.resetModules()
    configState.cookieYesSiteKey = 'console-site-key'
    configState.webAppCookieYesSiteKey = 'webapp-site-key'
    configState.isProd = true
    configState.webPrefix = 'https://cloud.dify.ai'
    queryClient = new QueryClient({
      defaultOptions: { queries: { enabled: false, retry: false, staleTime: Infinity } },
    })
    previousRegistration = window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY)
    window.sessionStorage.removeItem(REGISTRATION_SUCCESS_STORAGE_KEY)
    queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, {
      deployment_edition: 'CLOUD',
      webapp_url: 'https://udify.app',
    } as never)
    setLocationHost('cloud.dify.ai')
    document.documentElement.dataset.cspNonce = 'test-nonce'
  })

  afterEach(() => {
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: originalLocation,
    })
    delete document.documentElement.dataset.cspNonce
    if (previousRegistration === null)
      window.sessionStorage.removeItem(REGISTRATION_SUCCESS_STORAGE_KEY)
    else window.sessionStorage.setItem(REGISTRATION_SUCCESS_STORAGE_KEY, previousRegistration)
    queryClient.clear()
  })

  it.each([
    { key: 'webapp-site-key', status: 'configured' },
    { key: '', status: 'unset' },
  ])(
    'uses the Console site key on the Console host with the Web App key $status',
    async ({ key }) => {
      configState.webAppCookieYesSiteKey = key
      await renderCloudAnalytics()
      expect(mockBoundary).toHaveBeenCalledWith({
        cookieYesSiteKey: 'console-site-key',
        nonce: 'test-nonce',
        webAppOnly: false,
        isEmbedded: false,
      })
    },
  )

  it('uses the Web App site key and consumer analytics on the Web App host', async () => {
    delete document.documentElement.dataset.cspNonce
    setLocationHost('udify.app')
    await renderCloudAnalytics()
    expect(mockBoundary).toHaveBeenCalledWith({
      cookieYesSiteKey: 'webapp-site-key',
      nonce: undefined,
      webAppOnly: true,
      isEmbedded: false,
    })
  })

  it('disables Web App analytics when only the Console site key is configured', async () => {
    configState.webAppCookieYesSiteKey = ''
    setLocationHost('udify.app')

    await renderCloudAnalytics()

    expect(mockBoundary).not.toHaveBeenCalled()
    const { getAnalyticsConsent } = await import('../consent-store')
    expect(getAnalyticsConsent()).toBe('disabled')
  })

  it.each(['cloud.dify.ai', 'udify.app'])(
    'disables analytics on %s without the Console site key',
    async (host) => {
      configState.cookieYesSiteKey = ''
      setLocationHost(host)

      await renderCloudAnalytics()

      expect(mockBoundary).not.toHaveBeenCalled()
      const { getAnalyticsConsent } = await import('../consent-store')
      expect(getAnalyticsConsent()).toBe('disabled')
    },
  )

  it('does not render on a different host', async () => {
    setLocationHost('customer.example.com')

    await renderCloudAnalytics()

    expect(mockBoundary).not.toHaveBeenCalled()
    const { getAnalyticsConsent } = await import('../consent-store')
    expect(getAnalyticsConsent()).toBe('disabled')
  })

  it.each(['COMMUNITY', 'ENTERPRISE'] as const)(
    'disables analytics when deployment edition is %s',
    async (deploymentEdition) => {
      queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, {
        deployment_edition: deploymentEdition,
      } as never)
      await renderCloudAnalytics()

      expect(mockBoundary).not.toHaveBeenCalled()
    },
  )

  it('suspends analytics without deleting pending registration state when System Features are unavailable', async () => {
    queryClient.removeQueries({ queryKey: systemFeaturesQueryOptions().queryKey })
    window.sessionStorage.setItem(REGISTRATION_SUCCESS_STORAGE_KEY, 'pending-marker')

    await renderCloudAnalytics()

    expect(mockBoundary).not.toHaveBeenCalled()
    const { getAnalyticsConsent } = await import('../consent-store')
    expect(getAnalyticsConsent()).toBe('unknown')
    expect(window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY)).toBe('pending-marker')
  })
})
