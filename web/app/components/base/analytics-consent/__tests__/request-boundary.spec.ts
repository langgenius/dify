import { getCloudAnalyticsScope } from '../request-boundary'

const baseRequest = {
  cookieYesSiteKey: 'site-key',
  deploymentEdition: 'CLOUD',
  isProd: true,
  requestHost: 'cloud.dify.ai',
  webPrefix: 'https://cloud.dify.ai',
  appWebUrl: 'https://udify.app',
} as const

describe('cloud analytics request boundary', () => {
  it('enables first-party Cloud requests', () => {
    expect(getCloudAnalyticsScope(baseRequest)).toBe('console')
  })

  it('enables the custom-event runtime on the configured Cloud Web App host', () => {
    expect(getCloudAnalyticsScope({ ...baseRequest, requestHost: 'udify.app' })).toBe('webapp')
  })

  it.each([
    { cookieYesSiteKey: '', reason: 'missing CookieYes configuration' },
    { deploymentEdition: 'COMMUNITY' as const, reason: 'non-Cloud edition' },
    { isProd: false, reason: 'non-production environment' },
    { requestHost: 'another-app.example.com', reason: 'unconfigured published app host' },
    { requestHost: 'customer.example.com', reason: 'custom host' },
    { webPrefix: undefined, reason: 'missing console origin' },
  ])('disables analytics for $reason', ({ reason: _reason, ...override }) => {
    expect(getCloudAnalyticsScope({ ...baseRequest, ...override })).toBeUndefined()
  })

  it('uses the first forwarded host and compares hosts case-insensitively', () => {
    expect(
      getCloudAnalyticsScope({
        ...baseRequest,
        requestHost: 'CLOUD.DIFY.AI, internal-proxy:3000',
      }),
    ).toBe('console')
  })
})
