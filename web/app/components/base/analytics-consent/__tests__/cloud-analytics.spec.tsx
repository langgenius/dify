import { QueryClient } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { REGISTRATION_SUCCESS_STORAGE_KEY } from '@/app/components/base/amplitude/registration-session-state'
import { consoleQueryKey } from '@/test/console/operation-hooks'

let queryClient: QueryClient
const systemFeaturesQueryKey = consoleQueryKey('systemFeatures.get')

type ConfigState = {
  cookieYesSiteKey: string
  webAppCookieYesSiteKey: string | undefined
  isProd: boolean
  webPrefix: string | undefined
}

const { configState, mockHeadersGet, mockBoundary } = vi.hoisted(() => ({
  configState: {
    cookieYesSiteKey: 'console-site-key',
    webAppCookieYesSiteKey: 'webapp-site-key',
    isProd: true,
    webPrefix: 'https://cloud.dify.ai',
  } as ConfigState,
  mockHeadersGet: vi.fn(),
  mockBoundary: vi.fn(),
}))

vi.mock('@/features/system-features/server', () => ({
  getOptionalSystemFeatures: async () => queryClient.getQueryData(systemFeaturesQueryKey),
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
}))

vi.mock('@/env', () => ({
  env: {
    get NEXT_PUBLIC_WEBAPP_COOKIEYES_SITE_KEY() {
      return configState.webAppCookieYesSiteKey
    },
  },
}))

vi.mock('@/next/headers', () => ({
  headers: async () => ({ get: mockHeadersGet }),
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

async function getCloudAnalyticsResult() {
  const { CloudAnalytics } = await import('../cloud-analytics')
  return CloudAnalytics()
}

async function renderCloudAnalytics() {
  return render(await getCloudAnalyticsResult())
}

describe('CloudAnalytics', () => {
  let previousRegistration: string | null

  beforeEach(() => {
    vi.clearAllMocks()
    vi.resetModules()
    configState.cookieYesSiteKey = 'console-site-key'
    configState.webAppCookieYesSiteKey = 'webapp-site-key'
    configState.isProd = true
    configState.webPrefix = 'https://cloud.dify.ai'
    queryClient = new QueryClient()
    previousRegistration = window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY)
    window.sessionStorage.removeItem(REGISTRATION_SUCCESS_STORAGE_KEY)
    queryClient.setQueryData(systemFeaturesQueryKey, {
      deployment_edition: 'CLOUD',
      webapp_url: 'https://udify.app',
    })
    mockHeadersGet.mockImplementation((name: string) => {
      const values: Record<string, string> = {
        host: 'cloud.dify.ai',
        'x-nonce': 'test-nonce',
      }
      return values[name] ?? null
    })
  })

  afterEach(() => {
    if (previousRegistration === null)
      window.sessionStorage.removeItem(REGISTRATION_SUCCESS_STORAGE_KEY)
    else window.sessionStorage.setItem(REGISTRATION_SUCCESS_STORAGE_KEY, previousRegistration)
    queryClient.clear()
  })

  it('uses the Console site key on the Console host when both keys are set', async () => {
    await renderCloudAnalytics()
    expect(mockBoundary).toHaveBeenCalledWith({
      cookieYesSiteKey: 'console-site-key',
      nonce: 'test-nonce',
      webAppOnly: false,
      isEmbedded: false,
    })
  })

  it('uses the Web App site key and consumer analytics on the forwarded Web App host', async () => {
    mockHeadersGet.mockImplementation((name: string) => {
      if (name === 'x-forwarded-host') return 'udify.app, internal-proxy:3000'
      return name === 'host' ? 'internal-proxy:3000' : null
    })
    await renderCloudAnalytics()
    expect(mockBoundary).toHaveBeenCalledWith({
      cookieYesSiteKey: 'webapp-site-key',
      webAppOnly: true,
      isEmbedded: false,
    })
  })

  it('disables Web App analytics when only the Console site key is configured', async () => {
    configState.webAppCookieYesSiteKey = undefined
    mockHeadersGet.mockImplementation((name: string) => (name === 'host' ? 'udify.app' : null))

    await renderCloudAnalytics()

    expect(mockBoundary).not.toHaveBeenCalled()
    const { getAnalyticsConsent } = await import('../consent-store')
    expect(getAnalyticsConsent()).toBe('disabled')
  })

  it('enables Web App analytics when only the Web App site key is configured', async () => {
    configState.cookieYesSiteKey = ''
    mockHeadersGet.mockImplementation((name: string) => (name === 'host' ? 'udify.app' : null))

    await renderCloudAnalytics()

    expect(mockBoundary).toHaveBeenCalledWith({
      cookieYesSiteKey: 'webapp-site-key',
      webAppOnly: true,
      isEmbedded: false,
    })
  })

  it('disables Console analytics when only the Web App site key is configured', async () => {
    configState.cookieYesSiteKey = ''

    await renderCloudAnalytics()

    expect(mockBoundary).not.toHaveBeenCalled()
    const { getAnalyticsConsent } = await import('../consent-store')
    expect(getAnalyticsConsent()).toBe('disabled')
  })

  it.each(['iframe', 'frame'])(
    'passes the %s document context to the layout boundary',
    async (destination) => {
      mockHeadersGet.mockImplementation((name: string) => {
        const values: Record<string, string> = {
          host: 'udify.app',
          'sec-fetch-dest': destination,
        }
        return values[name] ?? null
      })

      await renderCloudAnalytics()
      expect(mockBoundary).toHaveBeenCalledWith({
        cookieYesSiteKey: 'webapp-site-key',
        webAppOnly: true,
        isEmbedded: true,
      })
    },
  )

  it('does not render on a different host', async () => {
    mockHeadersGet.mockImplementation((name: string) => {
      const values: Record<string, string> = {
        host: 'customer.example.com',
      }
      return values[name] ?? null
    })

    const result = await getCloudAnalyticsResult()
    render(result)

    expect(mockBoundary).not.toHaveBeenCalled()
    expect(result).not.toBeNull()
    const { getAnalyticsConsent } = await import('../consent-store')
    expect(getAnalyticsConsent()).toBe('disabled')
  })

  it.each(['COMMUNITY', 'ENTERPRISE'] as const)(
    'disables analytics when deployment edition is %s',
    async (deploymentEdition) => {
      queryClient.setQueryData(systemFeaturesQueryKey, { deployment_edition: deploymentEdition })
      await renderCloudAnalytics()

      expect(mockBoundary).not.toHaveBeenCalled()
    },
  )

  it('suspends analytics without deleting pending registration state when System Features are unavailable', async () => {
    queryClient.removeQueries({ queryKey: systemFeaturesQueryKey })
    window.sessionStorage.setItem(REGISTRATION_SUCCESS_STORAGE_KEY, 'pending-marker')

    const result = await getCloudAnalyticsResult()
    render(result)

    expect(mockBoundary).not.toHaveBeenCalled()
    const { getAnalyticsConsent } = await import('../consent-store')
    expect(getAnalyticsConsent()).toBe('unknown')
    expect(window.sessionStorage.getItem(REGISTRATION_SUCCESS_STORAGE_KEY)).toBe('pending-marker')
  })
})
