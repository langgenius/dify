import type { CookieRewriteOptions, DevProxyConfig } from '@langgenius/dev-proxy'
import {
  rewriteCookieHeaderForUpstream,
  rewriteSetCookieHeadersForLocal,
} from '@langgenius/dev-proxy'

const loadConfig = async (prefix: string) => {
  vi.stubEnv('DEV_PROXY_TARGET', 'https://cloud.example.com')
  vi.stubEnv('NEXT_PUBLIC_COOKIE_NAME_PREFIX', prefix)
  vi.resetModules()
  const { default: config } = await import('../dev-proxy.config')
  return config as DevProxyConfig
}

describe('dev proxy auth cookie prefix', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.resetModules()
  })

  it.each(['', 'dify-'])('uses prefix %s for cookie rewrite and session import', async (prefix) => {
    const config = await loadConfig(prefix)
    const route = config.routes.find((candidate) =>
      (Array.isArray(candidate.paths) ? candidate.paths : [candidate.paths]).includes(
        '/console/api',
      ),
    )
    expect(route).toBeDefined()

    const rewrite = route!.cookieRewrite as CookieRewriteOptions
    expect(rewrite.csrfHeader?.cookieName).toBe(`${prefix}csrf_token`)
    expect(rewrite.hostPrefixCookies).toContain(`${prefix}access_token`)
    expect(rewrite.hostPrefixCookies).toContain(`${prefix}refresh_token`)
    const passportMatcher = rewrite.hostPrefixCookies?.find(
      (matcher): matcher is RegExp => matcher instanceof RegExp,
    )
    expect(passportMatcher?.test(`${prefix}passport-app`)).toBe(true)
    expect(
      rewriteCookieHeaderForUpstream(`${prefix}access_token=abc`, {
        ...rewrite,
        useHostPrefix: true,
      }),
    ).toBe(`__Host-${prefix}access_token=abc`)
    expect(
      rewriteSetCookieHeadersForLocal([`__Host-${prefix}refresh_token=def; Path=/`], rewrite),
    ).toEqual([`${prefix}refresh_token=def; Path=/`])
    expect(config.sessionImport?.cookieName).toBe(`${prefix}refresh_token`)
  })
})
