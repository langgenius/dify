// @vitest-environment node

import fs from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { precompress } from '../../scripts/precompress'

const configuration = vi.hoisted(() => ({
  NEXT_PUBLIC_BASE_PATH: '',
  NEXT_PUBLIC_ALLOW_EMBED: false,
  NEXT_PUBLIC_CSP_WHITELIST: '',
  WEBAPP_ACCESS_PREFLIGHT_URL: undefined as string | undefined,
  WEBAPP_ACCESS_PREFLIGHT_PROXY_SECRET: undefined as string | undefined,
}))

vi.mock('@/env', () => ({
  env: configuration,
  getDatasetMap: () => ({
    'data-base-path': configuration.NEXT_PUBLIC_BASE_PATH,
  }),
}))

describe('loadServerEnvFiles', () => {
  let tempDir: string

  beforeEach(() => {
    tempDir = fs.mkdtempSync(path.join(tmpdir(), 'dify-web-env-'))
  })

  afterEach(() => {
    fs.rmSync(tempDir, { recursive: true, force: true })
  })

  it('loads .env* files in Next/Vite precedence without overwriting existing process.env keys', async () => {
    const { loadServerEnvFiles } = await import('../load-env')
    fs.writeFileSync(
      path.join(tempDir, '.env'),
      'NEXT_PUBLIC_API_PREFIX=http://from-dotenv/console/api\n',
    )
    fs.writeFileSync(
      path.join(tempDir, '.env.production'),
      `NEXT_PUBLIC_API_PREFIX=http://from-production/console/api\nPASSWORD=pa$$word\n`,
    )
    fs.writeFileSync(
      path.join(tempDir, '.env.local'),
      'NEXT_PUBLIC_API_PREFIX=http://from-local/console/api\nLOCAL_ONLY=from-local\n',
    )
    fs.writeFileSync(
      path.join(tempDir, '.env.production.local'),
      'NEXT_PUBLIC_API_PREFIX=http://from-prod-local/console/api\nSHELL_OVERRIDE=from-file\n',
    )

    const targetEnv: NodeJS.ProcessEnv = {
      NODE_ENV: 'production',
      SHELL_OVERRIDE: 'from-shell',
    }

    loadServerEnvFiles({
      envDir: tempDir,
      nodeEnv: 'production',
      targetEnv,
    })

    expect(targetEnv.NEXT_PUBLIC_API_PREFIX).toBe('http://from-prod-local/console/api')
    expect(targetEnv.LOCAL_ONLY).toBe('from-local')
    expect(targetEnv.PASSWORD).toBe('pa$$word')
    expect(targetEnv.SHELL_OVERRIDE).toBe('from-shell')
  })
})

describe('Node & Cloudflare Worker static assets and error handoff', () => {
  let clientDir: string
  const fetchMock = vi.fn<typeof fetch>()

  beforeEach(() => {
    clientDir = fs.mkdtempSync(path.join(tmpdir(), 'dify-web-client-'))
    fs.mkdirSync(path.join(clientDir, 'assets'), { recursive: true })
    fs.writeFileSync(
      path.join(clientDir, 'index.html'),
      '<!doctype html><html><head><link rel="icon" href="/favicon.ico" /></head><body><div id="root"></div></body></html>',
    )
    fs.writeFileSync(path.join(clientDir, 'assets/app-123.js'), 'console.log("ok")')
    fs.writeFileSync(path.join(clientDir, 'favicon.ico'), 'ico-bytes')

    configuration.NEXT_PUBLIC_BASE_PATH = ''
    configuration.WEBAPP_ACCESS_PREFLIGHT_URL = undefined
    configuration.WEBAPP_ACCESS_PREFLIGHT_PROXY_SECRET = undefined
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fs.rmSync(clientDir, { recursive: true, force: true })
  })

  it('serves existing /assets/* with immutable caching and gzip compression, and returns 404 no-store for missing bundles on Node', async () => {
    const largeBundleSource = 'console.log("ok");\n'.repeat(100)
    fs.writeFileSync(path.join(clientDir, 'assets/app-large.js'), largeBundleSource)

    const { createNodeWebApp } = await import('../node-app')
    const app = createNodeWebApp({ clientDistDir: clientDir })

    const okRes = await app.fetch(new Request('http://localhost:3000/assets/app-123.js'))
    expect(okRes.status).toBe(200)
    expect(okRes.headers.get('cache-control')).toBe('public, max-age=31536000, immutable')
    expect(await okRes.text()).toBe('console.log("ok")')

    const compressedRes = await app.fetch(
      new Request('http://localhost:3000/assets/app-large.js', {
        headers: { 'Accept-Encoding': 'gzip, deflate' },
      }),
    )
    expect(compressedRes.status).toBe(200)
    expect(compressedRes.headers.get('cache-control')).toBe('public, max-age=31536000, immutable')
    expect(compressedRes.headers.get('content-encoding')).toBe('gzip')
    expect(compressedRes.headers.get('vary')).toContain('Accept-Encoding')
    const decompressed = zlib
      .gunzipSync(new Uint8Array(await compressedRes.arrayBuffer()))
      .toString('utf-8')
    expect(decompressed).toBe(largeBundleSource)

    const missingRes = await app.fetch(new Request('http://localhost:3000/assets/missing-chunk.js'))
    expect(missingRes.status).toBe(404)
    expect(missingRes.headers.get('cache-control')).toBe('no-store')
    expect(missingRes.headers.get('content-type')).not.toContain('text/html')
  })

  it.each([
    { accept: 'gzip, deflate, br, zstd', encoding: 'gzip', decode: zlib.gunzipSync },
    { accept: 'gzip, deflate', encoding: 'gzip', decode: zlib.gunzipSync },
    {
      accept: 'identity',
      encoding: null,
      decode: (body: Uint8Array) => new TextDecoder().decode(body),
    },
  ])('serves precompressed files to clients that accept $accept', async (row) => {
    const source = 'console.log("ok");\n'.repeat(100)
    const files = ['assets/app-large.js', 'worker.mjs']
    for (const file of files) fs.writeFileSync(path.join(clientDir, file), source)
    await precompress(clientDir, 2)

    const { createNodeWebApp } = await import('../node-app')
    const app = createNodeWebApp({ clientDistDir: clientDir })
    const request = (file: string, headers = {}) =>
      app.fetch(
        new Request(`http://localhost:3000/${file}`, {
          headers: { 'Accept-Encoding': row.accept, ...headers },
        }),
      )

    for (const file of files) {
      const res = await request(file)
      const body = new Uint8Array(await res.arrayBuffer())
      expect(res.status).toBe(200)
      expect(res.headers.get('content-type')).toContain('text/javascript')
      expect(res.headers.get('content-encoding')).toBe(row.encoding)
      expect(res.headers.get('vary')).toBe('Accept-Encoding')
      // Only a file from disk has a known length; a response compressed on the fly has none.
      expect(res.headers.get('content-length')).toBe(String(body.length))
      expect(row.decode(body).toString()).toBe(source)
    }

    const etag = (await request('worker.mjs')).headers.get('etag') ?? ''
    const unchanged = await request('worker.mjs', { 'If-None-Match': etag })
    expect(unchanged.status).toBe(304)
    expect(unchanged.headers.get('content-encoding')).toBeNull()
  })

  it('answers a missing Next.js chunk with 404 instead of the SPA document', async () => {
    const { createNodeWebApp } = await import('../node-app')
    const app = createNodeWebApp({ clientDistDir: clientDir })

    const res = await app.fetch(new Request('http://localhost:3000/_next/static/chunks/old.js'))
    expect(res.status).toBe(404)
    expect(res.headers.get('cache-control')).toBe('no-store')
    expect(res.headers.get('content-type')).not.toContain('text/html')
  })

  it.each([
    { name: 'a webhook delivery', path: '/triggers/webhook/x', method: 'POST', status: 404 },
    { name: 'a POST to a page', path: '/apps', method: 'POST', status: 404 },
    { name: 'a HEAD of a page', path: '/apps', method: 'HEAD', status: 200 },
    { name: 'the console API', path: '/console/api/system-features', status: 404 },
    { name: 'the web app API', path: '/api/site', status: 404 },
    { name: 'the service API', path: '/v1/info', status: 404 },
    { name: 'the OpenAPI', path: '/openapi/v1/mcp', status: 404 },
    { name: 'a backend file', path: '/files/id/file-preview', status: 404 },
    { name: 'a plugin endpoint', path: '/e/hook/path', status: 404 },
    { name: 'the MCP server', path: '/mcp/server/x/mcp', status: 404 },
    { name: 'the socket', path: '/socket.io', status: 404 },
    { name: 'a trigger', path: '/triggers/webhook/x', status: 404 },
    { name: 'an IM callback', path: '/callbacks/human-input/v2/im/x', status: 404 },
    { name: 'OAuth discovery', path: '/.well-known/openid-configuration', status: 404 },
    { name: 'a backend path in a browser', path: '/api/x', accept: 'text/html', status: 404 },
    { name: 'a backend path below the base path', path: '/dify/api/x', base: '/dify', status: 404 },
    { name: 'a missing script', path: '/vs/none.js', status: 404 },
    { name: 'a missing image', path: '/logo/none.PNG', accept: 'image/*,*/*;q=0.8', status: 404 },
    { name: 'a page that shares a prefix', path: '/apiary', status: 200 },
    { name: 'a dataset API page', path: '/datasets/id/api', status: 200 },
    { name: 'a page with a dot', path: '/marketplace/creator/jane.doe', status: 200 },
    {
      name: 'a page that looks like a file',
      path: '/marketplace/creator/next.js',
      accept: 'text/html,*/*;q=0.8',
      status: 200,
    },
  ])('answers $name with $status', async ({ path, method, accept, base = '', status }) => {
    configuration.NEXT_PUBLIC_BASE_PATH = base
    const { createNodeWebApp } = await import('../node-app')
    const app = createNodeWebApp({ clientDistDir: clientDir })

    const res = await app.fetch(
      new Request(`http://localhost:3000${path}`, { method, headers: accept ? { accept } : {} }),
    )
    expect(res.status).toBe(status)
    expect(!!res.headers.get('content-type')?.includes('text/html')).toBe(status === 200)
    expect(res.headers.get('cache-control')).toContain('no-store')
  })

  it('revalidates public files that keep their name across releases', async () => {
    const { createNodeWebApp } = await import('../node-app')
    const app = createNodeWebApp({ clientDistDir: clientDir })
    const requestIcon = (etag?: string) =>
      app.fetch(
        new Request('http://localhost:3000/favicon.ico', {
          headers: etag ? { 'If-None-Match': etag } : {},
        }),
      )

    const first = await requestIcon()
    expect(first.status).toBe(200)
    expect(first.headers.get('cache-control')).toBe('public, max-age=0')
    expect(await first.text()).toBe('ico-bytes')
    const etag = first.headers.get('etag') ?? ''

    expect((await requestIcon(etag)).status).toBe(304)

    fs.writeFileSync(path.join(clientDir, 'favicon.ico'), 'new-ico-bytes')
    const changed = await requestIcon(etag)
    expect(changed.status).toBe(200)
    expect(await changed.text()).toBe('new-ico-bytes')
  })

  it.each([
    { from: '//chat/token?x=1', to: '/chat/token?x=1' },
    { from: '/account//oauth/authorize', to: '/account/oauth/authorize' },
    { from: '//evil.example//', to: '/evil.example' },
  ])('redirects $from to its canonical path', async ({ from, to }) => {
    const { createWebServerApp } = await import('../app')
    const app = createWebServerApp({ getIndexHtml: () => '<!doctype html><html></html>' })

    const res = await app.fetch(new Request(`https://cloud.example${from}`))
    expect(res.status).toBe(308)
    expect(res.headers.get('location')).toBe(to)
  })

  it.each([
    { pathname: '/account/oauth/authorize', framing: 'DENY' },
    { pathname: '/account/oauth/%61uthorize', framing: 'DENY' },
    { pathname: '/%64evice', framing: 'DENY' },
    { pathname: '/account/knowledge-agent/authorize', framing: 'DENY' },
    { pathname: '/apps', framing: null },
    { pathname: '/dify/device', basePath: '/dify', framing: 'DENY' },
    { pathname: '/DIFY/device', basePath: '/dify', framing: 'DENY' },
    { pathname: '/dify/apps', basePath: '/dify', framing: null },
  ])('answers $pathname with framing $framing while embedding is allowed', async (row) => {
    configuration.NEXT_PUBLIC_ALLOW_EMBED = true
    configuration.NEXT_PUBLIC_BASE_PATH = row.basePath ?? ''
    try {
      const { createWebServerApp } = await import('../app')
      const app = createWebServerApp({ getIndexHtml: () => '<!doctype html><html></html>' })

      const res = await app.fetch(new Request(`https://cloud.example${row.pathname}`))
      expect(res.status).toBe(200)
      expect(res.headers.get('x-frame-options')).toBe(row.framing)
    } finally {
      configuration.NEXT_PUBLIC_ALLOW_EMBED = false
    }
  })

  it('keeps `$` sequences in configured values literal', async () => {
    const { injectSpaHtmlRuntime } = await import('../html')
    const html = injectSpaHtmlRuntime('<!doctype html><html lang="en"><body></body></html>', {
      extraAttributes: { 'data-site-about': "x $& $' $1 y" },
    })
    expect(html).toContain(`data-site-about="x $&amp; $' $1 y">`)
  })

  it('dispatches basePath-prefixed bundles and public files to ASSETS in Cloudflare Worker', async () => {
    configuration.NEXT_PUBLIC_BASE_PATH = '/dify'
    const worker = (await import('../worker')).default

    const assetsFetch = vi.fn(async (reqInput: Request | URL | string) => {
      const req = reqInput instanceof Request ? reqInput : new Request(reqInput)
      const pathname = new URL(req.url).pathname
      if (pathname === '/assets/app-123.js') {
        return new Response('console.log("worker-bundle")', {
          status: 200,
          headers: { 'content-type': 'application/javascript' },
        })
      }
      if (pathname === '/favicon.ico') {
        return new Response('worker-ico', {
          status: 200,
          headers: { 'content-type': 'image/x-icon' },
        })
      }
      if (pathname === '/index.html') {
        return new Response('<!doctype html><html><body><div id="root"></div></body></html>', {
          status: 200,
          headers: { 'content-type': 'text/html' },
        })
      }
      return new Response('Not Found', { status: 404 })
    })

    const workerEnv = {
      NEXT_PUBLIC_BASE_PATH: '/dify',
      ASSETS: { fetch: assetsFetch },
    }

    const bundleRes = await worker.fetch(
      new Request('https://example.com/dify/assets/app-123.js'),
      workerEnv,
    )
    expect(bundleRes.status).toBe(200)
    expect(bundleRes.headers.get('cache-control')).toBe('public, max-age=31536000, immutable')
    expect(await bundleRes.text()).toBe('console.log("worker-bundle")')

    const missingBundleRes = await worker.fetch(
      new Request('https://example.com/dify/assets/missing.js'),
      workerEnv,
    )
    expect(missingBundleRes.status).toBe(404)
    expect(missingBundleRes.headers.get('cache-control')).toBe('no-store')

    const iconRes = await worker.fetch(
      new Request('https://example.com/dify/favicon.ico'),
      workerEnv,
    )
    expect(iconRes.status).toBe(200)
    expect(await iconRes.text()).toBe('worker-ico')

    const docRes = await worker.fetch(new Request('https://example.com/dify/apps'), workerEnv)
    expect(docRes.status).toBe(200)
    expect(await docRes.text()).toContain('data-base-path="/dify"')

    const trailingRefreshRes = await worker.fetch(
      new Request('https://example.com/dify/auth/refresh/?redirect_url=%2Fapps'),
      workerEnv,
    )
    expect(trailingRefreshRes.status).toBe(308)
    expect(trailingRefreshRes.headers.get('location')).toBe(
      '/dify/auth/refresh?redirect_url=%2Fapps',
    )

    const protocolRelativeSlashRes = await worker.fetch(
      new Request('https://example.com//evil.example/?x=1'),
      workerEnv,
    )
    expect(protocolRelativeSlashRes.status).toBe(308)
    expect(protocolRelativeSlashRes.headers.get('location')).toBe('/evil.example?x=1')
  })

  it('protects server routes from framing without overriding the policy they set', async () => {
    const { createWebServerApp } = await import('../app')
    const app = createWebServerApp({ getIndexHtml: () => '<!doctype html><html></html>' })

    const refresh = await app.fetch(new Request('https://cloud.example/auth/refresh'))
    expect(refresh.status).toBe(303)
    expect(refresh.headers.get('location')).toMatch(/^\/signin\?/)
    expect(refresh.headers.get('x-frame-options')).toBe('DENY')
    expect(refresh.headers.get('content-security-policy')).toBe("frame-ancestors 'none';")
  })

  it('injects verified visitor IP and CSP nonces into 404 preflight error HTML documents', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    configuration.NEXT_PUBLIC_CSP_WHITELIST = 'https://cdn.example.com'
    configuration.WEBAPP_ACCESS_PREFLIGHT_URL =
      'http://gateway.internal:8080/api/webapp/access-mode'
    configuration.WEBAPP_ACCESS_PREFLIGHT_PROXY_SECRET = 'unit-test-secret'
    fetchMock.mockResolvedValue(
      Response.json(
        { code: 'app_not_found', status: 404, message: 'App not found.' },
        { status: 404 },
      ),
    )

    try {
      const { createWebServerApp } = await import('../app')
      const app = createWebServerApp({
        getIndexHtml: () =>
          '<!doctype html><html><head><script>var t=1</script></head><body><div id="root"></div></body></html>',
      })

      const res = await app.fetch(
        new Request('https://apps.example/chat/missing-code', {
          headers: {
            'X-Dify-Webapp-Client-Ip': '203.0.113.42',
            'X-Dify-Webapp-Proxy-Secret': 'unit-test-secret',
          },
        }),
      )

      expect(res.status).toBe(404)
      const csp = res.headers.get('content-security-policy') ?? ''
      const nonceMatch = csp.match(/'nonce-([^']+)'/)
      expect(nonceMatch).not.toBeNull()
      const nonce = nonceMatch?.[1] ?? ''
      const html = await res.text()
      expect(html).toContain('data-app-unavailable="1"')
      expect(html).toContain('data-app-unavailable-ip="203.0.113.42"')
      expect(html).toContain(`data-csp-nonce="${nonce}"`)
      expect(html).toContain(`<script nonce="${nonce}">var t=1</script>`)
    } finally {
      configuration.NEXT_PUBLIC_CSP_WHITELIST = ''
      vi.unstubAllEnvs()
    }
  })

  it('serves the unavailable SPA document without visitor details for quota-disabled apps', async () => {
    configuration.WEBAPP_ACCESS_PREFLIGHT_URL =
      'http://gateway.internal:8080/api/webapp/access-mode'
    configuration.WEBAPP_ACCESS_PREFLIGHT_PROXY_SECRET = 'unit-test-secret'
    fetchMock.mockResolvedValue(
      Response.json({ code: 'webapp_disabled', status: 403 }, { status: 403 }),
    )
    const { createWebServerApp } = await import('../app')
    const app = createWebServerApp({ getIndexHtml: () => '<!doctype html><html></html>' })

    const response = await app.fetch(
      new Request('https://apps.example/chat/disabled-code', {
        headers: {
          'X-Dify-Webapp-Client-Ip': '203.0.113.42',
          'X-Dify-Webapp-Proxy-Secret': 'unit-test-secret',
        },
      }),
    )

    expect(response.status).toBe(403)
    expect(response.headers.get('cache-control')).toBe('no-store')
    const html = await response.text()
    expect(html).toContain('data-app-unavailable="1"')
    expect(html).toContain('data-app-unavailable-status="403"')
    expect(html).not.toContain('data-app-unavailable-ip')
  })
})

describe('SPA document', () => {
  it('preloads the files of the requested route ahead of the import map', async () => {
    const { injectRoutePreloads } = await import('../route-preloads')
    const preloads = {
      files: [
        '/assets/entry.js',
        '/assets/page.js',
        '/assets/page.css',
        '/assets/de.js',
        '/assets/de-bundle.js',
      ],
      routes: [
        ['/signin', [0, 1, 2]],
        ['/app/:appId/logs', [0]],
        ['/install', [0]],
      ],
      translations: [
        { routes: ['/signin'], files: { 'de-DE': 3 } },
        { routes: ['/app/:appId/logs'], files: { 'de-DE': 4 } },
      ],
    }
    const map = '<script type="importmap">{}</script>'
    const source = `<head>${map}<script type="dify/route-preloads">${JSON.stringify(preloads)}</script></head>`
    const hrefs = (pathname: string, locale = 'en-US') =>
      Array.from(
        injectRoutePreloads(source, { pathname, locale })
          .split(map)[0]!
          .matchAll(/href="([^"]+)"/g),
        ([, href]) => href,
      )

    expect(hrefs('/signin')).toEqual(['/assets/entry.js', '/assets/page.js', '/assets/page.css'])
    expect(hrefs('/signin', 'de-DE')).toContain('/assets/de.js')
    expect(hrefs('/app/123/logs', 'de-DE')).toEqual(['/assets/entry.js', '/assets/de-bundle.js'])
    expect(hrefs('/install', 'de-DE')).toEqual(['/assets/entry.js'])
    expect(hrefs('/unknown')).toEqual([])
    expect(injectRoutePreloads(source, undefined)).toBe(`<head>${map}</head>`)
  })

  // spec: webapp-auth-and-passport/my-apps-follows-the-console-appearance-from-visited-apps
  it('adds CSP nonces to the pre-paint theme bootstrap script in index.html and initializes data-theme before paint', async () => {
    const typeSafeUrl = await import('node:url')
    const vm = await import('node:vm')
    const { injectSpaHtmlRuntime } = await import('../html')

    const webRoot = path.resolve(path.dirname(typeSafeUrl.fileURLToPath(import.meta.url)), '../..')
    const rawIndexHtml = fs.readFileSync(path.join(webRoot, 'index.html'), 'utf-8')
    const injected = injectSpaHtmlRuntime(rawIndexHtml, { nonce: 'csp-nonce-xyz' })

    const headScriptMatch = injected.match(
      /<head>[\s\S]*?<script nonce="csp-nonce-xyz">([\s\S]*?)<\/script>[\s\S]*?<\/head>/,
    )
    const bootstrapSource = headScriptMatch?.[1] ?? ''
    expect(bootstrapSource).toContain('data-theme')
    expect(injected).toContain('<script nonce="csp-nonce-xyz" type="module"')

    const runBootstrap = (storedTheme: string | null, prefersDark: boolean, path = '/') => {
      const attrs = new Map<string, string>()
      const style: { colorScheme?: string } = {}
      const sandbox = {
        document: {
          documentElement: {
            setAttribute: (k: string, v: string) => attrs.set(k, v),
            dataset: { basePath: '/web' },
            style,
          },
        },
        localStorage: {
          getItem: (key: string) => (key === 'theme' ? storedTheme : null),
        },
        window: {
          location: new URL(path, 'https://apps.example'),
          URLSearchParams,
          matchMedia: () => ({ matches: prefersDark }),
        },
      }
      vm.runInNewContext(bootstrapSource, sandbox)
      return { dataTheme: attrs.get('data-theme'), colorScheme: style.colorScheme }
    }

    expect(runBootstrap('dark', false, '/web/my-apps?console_theme=light&login_code=code')).toEqual(
      {
        dataTheme: 'light',
        colorScheme: 'light',
      },
    )
    expect(runBootstrap('system', false, '/web/my-apps/?console_theme=dark').dataTheme).toBe('dark')
    expect(runBootstrap('dark', false, '/web/my-apps?console_theme=system').dataTheme).toBe('light')
    expect(runBootstrap('dark', false, '/web/my-apps?console_theme=unknown').dataTheme).toBe('dark')
    expect(runBootstrap('dark', false, '/web/chat/my-apps?console_theme=light').dataTheme).toBe(
      'dark',
    )
    expect(runBootstrap('dark', false)).toEqual({ dataTheme: 'dark', colorScheme: 'dark' })
    expect(runBootstrap('light', true)).toEqual({ dataTheme: 'light', colorScheme: 'light' })
    expect(runBootstrap(null, true)).toEqual({ dataTheme: 'dark', colorScheme: 'dark' })
    expect(runBootstrap('system', false)).toEqual({ dataTheme: 'light', colorScheme: 'light' })
  })
})
