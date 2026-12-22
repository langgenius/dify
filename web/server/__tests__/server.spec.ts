// @vitest-environment node

import fs from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'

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
      'NEXT_PUBLIC_API_PREFIX=http://from-dotenv/console/api\nBASE_ORIGIN=https://cloud.example\n',
    )
    fs.writeFileSync(
      path.join(tempDir, '.env.production'),
      `NEXT_PUBLIC_API_PREFIX=http://from-production/console/api\nEXPANDED_URL=\${BASE_ORIGIN}/api\nNESTED_API=$EXPANDED_URL/v1\nFALLBACK_PORT=\${UNSET_PORT:-3100}\nESCAPED_DOLLAR=\\$LITERAL\n`,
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
    expect(targetEnv.EXPANDED_URL).toBe('https://cloud.example/api')
    expect(targetEnv.NESTED_API).toBe('https://cloud.example/api/v1')
    expect(targetEnv.FALLBACK_PORT).toBe('3100')
    expect(targetEnv.ESCAPED_DOLLAR).toBe('$LITERAL')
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

  it('answers a missing Next.js chunk with 404 instead of the SPA document', async () => {
    const { createNodeWebApp } = await import('../node-app')
    const app = createNodeWebApp({ clientDistDir: clientDir })

    const res = await app.fetch(new Request('http://localhost:3000/_next/static/chunks/old.js'))
    expect(res.status).toBe(404)
    expect(res.headers.get('cache-control')).toBe('no-store')
    expect(res.headers.get('content-type')).not.toContain('text/html')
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

    const exploreRedirectRes = await worker.fetch(
      new Request('https://example.com/dify/explore/apps?pricing=open'),
      workerEnv,
    )
    expect(exploreRedirectRes.status).toBe(308)
    expect(exploreRedirectRes.headers.get('location')).toBe('/dify?pricing=open')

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

  it('resolves dist/client from both direct dist/server and split dist/server/assets chunk directories', async () => {
    const { resolveDefaultClientDistDir } = await import('../node-app')
    const distRoot = fs.mkdtempSync(path.join(tmpdir(), 'dify-web-dist-layout-'))

    try {
      const builtClientDir = path.join(distRoot, 'dist/client')
      const builtServerDir = path.join(distRoot, 'dist/server')
      const builtServerAssetsDir = path.join(distRoot, 'dist/server/assets')
      fs.mkdirSync(builtClientDir, { recursive: true })
      fs.mkdirSync(builtServerAssetsDir, { recursive: true })
      fs.writeFileSync(path.join(builtClientDir, 'index.html'), '<!doctype html><html></html>')

      expect(resolveDefaultClientDistDir(builtServerDir, '/unrelated')).toBe(builtClientDir)
      expect(resolveDefaultClientDistDir(builtServerAssetsDir, '/unrelated')).toBe(builtClientDir)
    } finally {
      fs.rmSync(distRoot, { recursive: true, force: true })
    }
  })
})

describe('spaDevPlugin preview server', () => {
  it('injects runtime HTML data attributes and serves basePath routes during Vite preview', async () => {
    const http = await import('node:http')
    const typeSafeUrl = await import('node:url')
    const { preview } = await import('vite-plus')
    const { spaDevPlugin } = await import('../../plugins/vite/spa-html')

    const httpGet = (url: string) =>
      new Promise<{
        status: number
        headers: import('node:http').IncomingHttpHeaders
        body: string
      }>((resolve, reject) => {
        http
          .get(url, (res) => {
            const chunks: Uint8Array[] = []
            res.on('data', (chunk: Uint8Array) => chunks.push(chunk))
            res.on('end', () => {
              const total = chunks.reduce((sum, c) => sum + c.byteLength, 0)
              const merged = new Uint8Array(total)
              let offset = 0
              for (const c of chunks) {
                merged.set(c, offset)
                offset += c.byteLength
              }
              resolve({
                status: res.statusCode ?? 0,
                headers: res.headers,
                body: new TextDecoder().decode(merged),
              })
            })
          })
          .on('error', reject)
      })

    const webRoot = path.resolve(path.dirname(typeSafeUrl.fileURLToPath(import.meta.url)), '../..')
    const previewRoot = fs.mkdtempSync(path.join(tmpdir(), 'dify-web-preview-'))
    const previewClientDir = path.join(previewRoot, 'dist/client')
    fs.mkdirSync(path.join(previewClientDir, 'assets'), { recursive: true })
    fs.writeFileSync(
      path.join(previewClientDir, 'index.html'),
      '<!doctype html><html><head></head><body><div id="root"></div></body></html>',
    )
    fs.writeFileSync(path.join(previewClientDir, 'assets/app-123.js'), 'console.log("preview-ok")')

    const previousBasePath = process.env.NEXT_PUBLIC_BASE_PATH
    const previousApiPrefix = process.env.NEXT_PUBLIC_API_PREFIX
    process.env.NEXT_PUBLIC_BASE_PATH = '/dify'
    process.env.NEXT_PUBLIC_API_PREFIX = 'http://preview-api:5001/console/api'

    let previewServer: Awaited<ReturnType<typeof preview>> | undefined
    try {
      previewServer = await preview({
        configFile: false,
        root: previewRoot,
        base: '/dify/',
        build: { outDir: 'dist/client' },
        preview: { port: 0, host: '127.0.0.1' },
        plugins: [spaDevPlugin(webRoot)],
      })

      const address = previewServer.httpServer.address()
      if (!address || typeof address === 'string') {
        throw new Error('Expected TCP address for preview server')
      }

      const docRes = await httpGet(`http://127.0.0.1:${address.port}/dify/apps`)
      expect(docRes.status).toBe(200)
      expect(docRes.body).toContain('data-base-path="/dify"')
      expect(docRes.body.match(/data-base-path=/g)).toHaveLength(1)
      expect(docRes.body).toContain('data-api-prefix="http://preview-api:5001/console/api"')

      const assetRes = await httpGet(`http://127.0.0.1:${address.port}/dify/assets/app-123.js`)
      expect(assetRes.status).toBe(200)
      expect(assetRes.headers['cache-control']).toBe('public, max-age=31536000, immutable')
      expect(assetRes.body).toBe('console.log("preview-ok")')
    } finally {
      if (previousBasePath === undefined) delete process.env.NEXT_PUBLIC_BASE_PATH
      else process.env.NEXT_PUBLIC_BASE_PATH = previousBasePath
      if (previousApiPrefix === undefined) delete process.env.NEXT_PUBLIC_API_PREFIX
      else process.env.NEXT_PUBLIC_API_PREFIX = previousApiPrefix
      previewServer?.httpServer.close()
      fs.rmSync(previewRoot, { recursive: true, force: true })
    }
  })

  it('preloads the files of the requested route ahead of the import map', async () => {
    const { injectRoutePreloads } = await import('../route-preloads')
    const preloads = {
      files: ['/assets/entry.js', '/assets/page.js', '/assets/page.css', '/assets/de.js'],
      routes: [
        ['/signin', [0, 1, 2]],
        ['/app/:appId/logs', [0]],
      ],
      namespaceRoutes: ['/signin'],
      namespaceFiles: { 'de-DE': 3 },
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
    expect(hrefs('/app/123/logs', 'de-DE')).toEqual(['/assets/entry.js'])
    expect(hrefs('/unknown')).toEqual([])
    expect(injectRoutePreloads(source, undefined)).toBe(`<head>${map}</head>`)
  })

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

    const runBootstrap = (storedTheme: string | null, prefersDark: boolean) => {
      const attrs = new Map<string, string>()
      const style: { colorScheme?: string } = {}
      const sandbox = {
        document: {
          documentElement: {
            setAttribute: (k: string, v: string) => attrs.set(k, v),
            style,
          },
        },
        localStorage: {
          getItem: (key: string) => (key === 'theme' ? storedTheme : null),
        },
        window: {
          matchMedia: () => ({ matches: prefersDark }),
        },
      }
      vm.runInNewContext(bootstrapSource, sandbox)
      return { dataTheme: attrs.get('data-theme'), colorScheme: style.colorScheme }
    }

    expect(runBootstrap('dark', false)).toEqual({ dataTheme: 'dark', colorScheme: 'dark' })
    expect(runBootstrap('light', true)).toEqual({ dataTheme: 'light', colorScheme: 'light' })
    expect(runBootstrap(null, true)).toEqual({ dataTheme: 'dark', colorScheme: 'dark' })
    expect(runBootstrap('system', false)).toEqual({ dataTheme: 'light', colorScheme: 'light' })
  })
})
