import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { canEmbedPath, proxy } from '@/proxy'

const mockEnv = vi.hoisted(() => ({
  NEXT_PUBLIC_ALLOW_EMBED: false,
  NEXT_PUBLIC_BASE_PATH: '',
  NEXT_PUBLIC_CSP_WHITELIST: 'https://example.com',
  NEXT_PUBLIC_MARKETPLACE_URL_PREFIX: '',
  NEXT_PUBLIC_TURNSTILE_SITE_KEY: '',
}))

vi.mock('@/env', () => ({
  env: mockEnv,
}))

// happy-dom's Request drops `Sec-*` headers, so pass the two fields the proxy reads.
const createRequest = (url: string, headers?: HeadersInit) =>
  ({ headers: new Headers(headers), url }) as Request

afterEach(() => {
  mockEnv.NEXT_PUBLIC_ALLOW_EMBED = false
  mockEnv.NEXT_PUBLIC_MARKETPLACE_URL_PREFIX = ''
  mockEnv.NEXT_PUBLIC_TURNSTILE_SITE_KEY = ''
  vi.unstubAllEnvs()
})

describe('proxy frame options', () => {
  const downloadPath =
    '/log-exports/cc92669f-d4ce-4799-8cc3-6ec9eed35c35/workflow/7e1a04c1-db70-4b2c-8339-a0059a999bc1/01929139-f338-7ee9-9a54-0f37d0271ab4'

  it.each([
    { origin: 'https://cloud.dify.ai', headers: { 'Sec-Fetch-Dest': 'iframe' } },
    { origin: 'http://dify.local', headers: undefined },
  ])(
    'allows the automatic download frame to set its own policy on $origin',
    async ({ origin, headers }) => {
      vi.stubEnv('NODE_ENV', 'production')
      const response = await proxy(
        createRequest(`${origin}${downloadPath}?auto_download=1`, headers),
      )

      expect(response.headers.get('x-frame-options')).toBeNull()
      expect(response.headers.get('content-security-policy')).toBeNull()
    },
  )

  it.each([
    [downloadPath, 'iframe'],
    [`${downloadPath}?auto_download=1`, 'document'],
    [`${downloadPath}/other?auto_download=1`, 'iframe'],
    ['/apps?auto_download=1', 'iframe'],
  ])('keeps the frame policy on %s requested as %s', async (path, destination) => {
    vi.stubEnv('NODE_ENV', 'production')
    const response = await proxy(
      createRequest(`https://cloud.dify.ai${path}`, { 'Sec-Fetch-Dest': destination }),
    )

    expect(response.headers.get('x-frame-options')).toBe('DENY')
    expect(response.headers.get('content-security-policy')).toContain("frame-ancestors 'none'")
  })

  it('should allow embedded share routes', () => {
    expect(canEmbedPath('/chatbot/token')).toBe(true)
    expect(canEmbedPath('/workflow/token')).toBe(true)
    expect(canEmbedPath('/completion/token')).toBe(true)
    expect(canEmbedPath('/webapp-signin')).toBe(true)
    expect(canEmbedPath('/agent/token')).toBe(true)
  })

  it('should deny non-embedded console routes by default', () => {
    expect(canEmbedPath('/chatty')).toBe(false)
    expect(canEmbedPath('/workflowish')).toBe(false)
    expect(canEmbedPath('/completionist')).toBe(false)
    expect(canEmbedPath('/webapp-signing')).toBe(false)
    expect(canEmbedPath('/agents')).toBe(false)
    expect(canEmbedPath('/agent-settings')).toBe(false)
    expect(canEmbedPath('/agentic')).toBe(false)
    expect(canEmbedPath('/agents/agent-1/access')).toBe(false)
    expect(canEmbedPath('/apps')).toBe(false)
  })

  it('should enforce frame ancestors on protected document routes', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    const response = await proxy(createRequest('https://cloud.dify.ai/device'))
    const contentSecurityPolicy = response.headers.get('content-security-policy')

    expect(response.headers.get('x-frame-options')).toBe('DENY')
    expect(contentSecurityPolicy).toContain("script-src 'self'")
    expect(contentSecurityPolicy).toContain("frame-ancestors 'none'")
  })

  it('should keep published app routes embeddable', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    const response = await proxy(createRequest('https://udify.app/chat/test-token'))
    const contentSecurityPolicy = response.headers.get('content-security-policy')

    expect(response.headers.get('x-frame-options')).toBeNull()
    expect(contentSecurityPolicy).toContain("script-src 'self'")
    expect(contentSecurityPolicy).not.toContain('frame-ancestors')
  })

  it('should allow Cloudflare Turnstile resources when its site key is configured', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    mockEnv.NEXT_PUBLIC_TURNSTILE_SITE_KEY = 'site-key-for-tests'

    const response = await proxy(createRequest('https://cloud.dify.ai/signin'))

    expect(response.headers.get('content-security-policy')).toContain(
      'https://challenges.cloudflare.com',
    )
  })

  it.each([
    '/device/code',
    '/Device/code',
    '/account/mcp/authorize?client_id=agent-client',
    '/account/MCP/authorize?client_id=agent-client',
    '/account/oauth/authorize?client_id=marketplace-client',
    '/Account/OAuth/Authorize?client_id=marketplace-client',
  ])('should protect the consent page %s when global embedding is enabled', async (path) => {
    mockEnv.NEXT_PUBLIC_ALLOW_EMBED = true
    const response = await proxy(createRequest(`https://cloud.dify.ai${path}`))

    expect(response.headers.get('x-frame-options')).toBe('DENY')
    expect(response.headers.get('content-security-policy')).toContain("frame-ancestors 'none'")
  })

  it('should deny framing for the Marketplace OAuth authorize route', async () => {
    const response = await proxy(
      createRequest('https://cloud.dify.ai/account/oauth/authorize?client_id=marketplace-client'),
    )

    expect(response.headers.get('x-frame-options')).toBe('DENY')
    expect(response.headers.get('content-security-policy')).toContain("frame-ancestors 'none'")
  })

  it('should allow framing Marketplace pages when a Marketplace origin is configured', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    mockEnv.NEXT_PUBLIC_MARKETPLACE_URL_PREFIX = 'https://marketplace.dify.ai'

    const response = await proxy(createRequest('https://cloud.dify.ai/marketplace'))

    expect(response.headers.get('content-security-policy') ?? '').toMatch(
      /frame-src[^;]*https:\/\/marketplace\.dify\.ai/,
    )
  })

  it('should not add a Marketplace frame origin when the prefix is unset', async () => {
    vi.stubEnv('NODE_ENV', 'production')

    const response = await proxy(createRequest('https://cloud.dify.ai/marketplace'))
    const contentSecurityPolicy = response.headers.get('content-security-policy') ?? ''

    expect(contentSecurityPolicy).toContain('frame-src')
    expect(contentSecurityPolicy).not.toContain('https://marketplace.dify.ai')
  })
})

describe('proxy CookieYes consent logging', () => {
  it('should allow CookieYes logging requests only through connect-src', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    const response = await proxy(createRequest('https://cloud.dify.ai/signin'))
    const contentSecurityPolicy = response.headers.get('content-security-policy')!
    const directives = Object.fromEntries(
      contentSecurityPolicy
        .split(';')
        .map((directive) => directive.trim().split(/\s+/))
        .filter(([name]) => name)
        .map(([name, ...sources]) => [name, sources]),
    )

    expect(directives['connect-src']).toContain('https://log.cookieyes.com')
    for (const directive of ['default-src', 'script-src', 'style-src', 'worker-src', 'media-src'])
      expect(directives[directive]).not.toContain('https://log.cookieyes.com')
  })
})
