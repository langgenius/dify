import type { DifyMock } from '@test/fixtures/dify-mock/server'
import type { Server } from 'node:http'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { FORBIDDEN_HINT, SLOW_STREAM_GAP_MS, startMock } from '@test/fixtures/dify-mock/server'
import { afterEach, beforeEach, describe, expect, it } from 'vite-plus/test'
import { LOGIN_REJECTED_HINT } from '@/errors/base'
import { Context } from '@/kernel/context'
import { catalog, CATALOG_PATH } from '@/plugins/catalog'
import { CONFIG_FILE_NAME } from '@/plugins/config'
import { http } from './index'

const SHORT_TIMEOUT_MS = 50
// Loose enough for headers (and the catalog fetch) on a loaded CI runner, still well under the stream gap.
const STREAM_HEADER_TIMEOUT_MS = SLOW_STREAM_GAP_MS / 4
const CATALOG_FIXTURE = readFileSync(join(__dirname, '../../../test/fixtures/catalog.json'))

let mock: DifyMock
let dir: string
const extraServers: Server[] = []
const extraDirs: string[] = []

function writeTimeout(ms: number): void {
  writeFileSync(join(dir, CONFIG_FILE_NAME), `http:\n  timeout: ${ms}\n`)
}

async function flushDeferred(ctx: Context): Promise<void> {
  for (const fn of [...ctx.deferred].reverse()) await fn()
}

beforeEach(async () => {
  mock = await startMock()
  dir = mkdtempSync(join(tmpdir(), 'difyctl-http-'))
  Object.assign(process.env, {
    DIFY_CONFIG_DIR: dir,
    DIFY_SERVER: mock.url,
    DIFY_TOKEN: 'dfoa_test',
  })
})
afterEach(async () => {
  await mock.stop()
  await Promise.all(
    extraServers.splice(0).map(
      (server) =>
        new Promise<void>((resolve, reject) => {
          server.close((err) => (err ? reject(err) : resolve()))
        }),
    ),
  )
  for (const extraDir of extraDirs.splice(0)) rmSync(extraDir, { recursive: true, force: true })
  for (const k of ['DIFY_CONFIG_DIR', 'DIFY_SERVER', 'DIFY_TOKEN', 'HTTP_PROXY', 'HTTPS_PROXY'])
    delete process.env[k]
})

const account = () => ({ method: 'GET', path: '/openapi/v1/account' })

describe('http plugin', () => {
  it('fetches the catalog on first use and sends bearer, fingerprint and user agent', async () => {
    const ctx = new Context()
    const res = await (await ctx.get(http)).request(account)
    expect(res.status).toBe(200)
    const c = await ctx.get(catalog)
    expect(c.loaded).toBe(true)
    expect(mock.lastRequest?.headers.authorization).toBe('Bearer dfoa_test')
    expect(mock.lastRequest?.headers['x-dify-catalog']).toBe(c.fingerprint)
    expect(mock.lastRequest?.headers['user-agent']).toMatch(/^difyctl\//)
  })

  it('on 412 refetches the catalog, rebuilds once and resends', async () => {
    const ctx = new Context()
    const h = await ctx.get(http)
    await h.request(account)
    const before = (await ctx.get(catalog)).fingerprint
    mock.setScenario('catalog-changed')
    let builds = 0
    const res = await h.request((cat) => {
      builds++
      return {
        method: 'GET',
        path: '/openapi/v1/account',
        headers: { 'x-build': String(cat.op('ping.workspace') !== undefined) },
      }
    })
    expect(res.status).toBe(200)
    expect(builds).toBe(2)
    expect(mock.lastRequest?.headers['x-build']).toBe('true')
    expect((await ctx.get(catalog)).fingerprint).not.toBe(before)
    expect(mock.requestCount).toBe(5) // catalog, account, account(412), catalog, account
  })

  it('a second 412 is a server error, exit 1, carrying the server hint', async () => {
    const h = await new Context().get(http)
    await h.request(account)
    mock.setScenario('always-stale')
    await expect(h.request(account)).rejects.toMatchObject({
      code: 'server_error',
      httpStatus: 412,
      hint: expect.stringContaining('X-Dify-Catalog'),
    })
  })

  it('a 404 refetches the catalog only when the server catalog moved', async () => {
    const ctx = new Context()
    const h = await ctx.get(http)
    await h.request(account)
    const gone = () => ({ method: 'GET', path: '/openapi/v1/gone' })
    const before = (await ctx.get(catalog)).fingerprint
    await expect(h.request(gone)).rejects.toMatchObject({ httpStatus: 404 })
    expect(mock.requestCount).toBe(4) // catalog, account, gone, catalog (unchanged, no resend)
    expect((await ctx.get(catalog)).fingerprint).toBe(before)
    mock.setScenario('catalog-changed')
    await expect(h.request(gone)).rejects.toMatchObject({ httpStatus: 404 })
    expect(mock.requestCount).toBe(7) // + gone, catalog, gone
    expect((await ctx.get(catalog)).fingerprint).not.toBe(before)
  })

  it('maps 401 to auth_expired and 429 to rate_limited', async () => {
    const h = await new Context().get(http)
    mock.setScenario('auth-expired')
    await expect(h.request(account)).rejects.toMatchObject({ code: 'auth_expired' })
    mock.setScenario('rate-limited')
    await expect(h.request(account)).rejects.toMatchObject({ code: 'rate_limited' })
  })

  it('a 401 names why a login stops working', async () => {
    const h = await new Context().get(http)
    mock.setScenario('auth-expired')
    await expect(h.request(account)).rejects.toMatchObject({ hint: LOGIN_REJECTED_HINT })
  })

  it("a 403 keeps the server's hint and never says to log in", async () => {
    const h = await new Context().get(http)
    mock.setScenario('forbidden')
    await expect(h.request(account)).rejects.toMatchObject({
      code: 'access_denied',
      message: 'you may not do this',
      hint: FORBIDDEN_HINT,
    })
  })

  it('a 403 without a server hint says permission denied', async () => {
    process.env.DIFY_TOKEN = 'sk-test-resource'
    const h = await new Context().get(http)
    mock.setScenario('resource-token')
    await expect(
      h.request(() => ({ method: 'GET', path: '/openapi/v1/account' })),
    ).rejects.toMatchObject({
      code: 'access_denied',
      httpStatus: 403,
      hint: expect.stringMatching(/^permission denied/),
    })
  })

  it('surfaces 5xx as server_error with the server body and details', async () => {
    const h = await new Context().get(http)
    mock.setScenario('server-5xx')
    await expect(h.request(account)).rejects.toMatchObject({
      code: 'server_error',
      httpStatus: 503,
      serverError: { code: 'server_5xx' },
    })
  })

  it('fails with catalog_unavailable when the catalog route is missing', async () => {
    mock.setScenario('no-catalog')
    await expect((await new Context().get(http)).request(account)).rejects.toMatchObject({
      code: 'catalog_unavailable',
    })
  })

  it('an auth:false request needs no catalog and sends no bearer', async () => {
    const ctx = new Context()
    const res = await (
      await ctx.get(http)
    ).request(() => ({ method: 'GET', path: '/openapi/v1/_version', auth: false }))
    expect(res.status).toBe(200)
    expect((await ctx.get(catalog)).loaded).toBe(false)
    expect(mock.lastRequest?.headers.authorization).toBeUndefined()
  })

  it('http.timeout bounds the headers, not the stream: a slow body still arrives whole', async () => {
    writeTimeout(STREAM_HEADER_TIMEOUT_MS)
    mock.setScenario('slow-stream')
    const res = await (
      await new Context().get(http)
    ).request(() => ({
      method: 'POST',
      path: '/openapi/v1/apps/app-1/chat:run',
      json: { app_id: 'app-1', inputs: {}, query: 'hi' },
    }))
    expect(res.status).toBe(200)
    // The gap between the two writes is four times the deadline.
    const body = await res.text()
    expect(body).toContain('"event":"message_end"')
    expect(body).toContain('"answer":"hi"')
  })

  it('cancels an active response stream when the caller aborts', async () => {
    mock.setScenario('slow-stream')
    const controller = new AbortController()
    const res = await (
      await new Context().get(http)
    ).request(() => ({
      method: 'POST',
      path: '/openapi/v1/apps/app-1/chat:run',
      json: { app_id: 'app-1', inputs: {}, query: 'hi' },
      signal: controller.signal,
    }))
    const reader = res.body!.getReader()
    expect((await reader.read()).done).toBe(false)

    controller.abort()

    await expect(reader.read()).rejects.toMatchObject({ name: 'AbortError' })
  })

  it('a server that never sends headers within the timeout is network_connection', async () => {
    writeTimeout(SHORT_TIMEOUT_MS)
    await expect(
      (await new Context().get(http)).request(() => ({
        method: 'GET',
        path: '/hang',
        auth: false,
      })),
    ).rejects.toMatchObject({
      code: 'network_connection',
      message: expect.stringContaining(`timed out after ${SHORT_TIMEOUT_MS}ms`),
    })
  })

  it('a catalog fetch failure names the status and the catalog path', async () => {
    mock.setScenario('no-catalog')
    await expect((await new Context().get(http)).request(account)).rejects.toMatchObject({
      code: 'catalog_unavailable',
      message: `failed to fetch the catalog: HTTP 404 from ${CATALOG_PATH}`,
      hint: expect.stringContaining('server is reachable'),
    })
  })

  it('an error with no body is named by its status', async () => {
    await expect(
      (await new Context().get(http)).request(() => ({
        method: 'GET',
        path: '/empty-error',
        auth: false,
      })),
    ).rejects.toMatchObject({ code: 'server_error', message: 'HTTP 503' })
  })

  // spec: cli-operation-output/http-failure-mapping
  it.each([
    [401, 'auth_expired'],
    [429, 'rate_limited'],
  ] as const)('keeps HTTP %i when the error body cannot be decoded', async (status, code) => {
    const server = createServer((_req, res) => {
      res.writeHead(status, { 'Content-Encoding': 'gzip' })
      res.end('invalid gzip')
    })
    extraServers.push(server)
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
    const addr = server.address()
    if (!addr || typeof addr === 'string') throw new Error('expected tcp address')
    process.env.DIFY_SERVER = `http://127.0.0.1:${addr.port}`

    const ctx = new Context()
    try {
      const client = await ctx.get(http)
      await expect(
        client.request(() => ({ method: 'GET', path: '/limited', auth: false })),
      ).rejects.toMatchObject({
        code,
        message: `HTTP ${status}`,
        httpStatus: status,
        method: 'GET',
        url: `${process.env.DIFY_SERVER}/limited`,
        serverError: undefined,
      })
    } finally {
      await flushDeferred(ctx)
    }
  })

  it('preserves basePath prefix for http(s) servers', async () => {
    const seenPaths: string[] = []
    const server = createServer((req, res) => {
      seenPaths.push(req.url ?? '')
      res.setHeader('content-type', 'application/json')
      if (req.url === '/prefix/openapi/v1/_catalog') {
        res.end(CATALOG_FIXTURE)
        return
      }
      res.end(JSON.stringify({ ok: true }))
    })
    extraServers.push(server)
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
    const addr = server.address()
    if (!addr || typeof addr === 'string') throw new Error('expected tcp address')

    process.env.DIFY_SERVER = `http://127.0.0.1:${addr.port}/prefix/`
    const ctx = new Context()
    try {
      const res = await (await ctx.get(http)).request(account)
      expect(res.status).toBe(200)
      expect(seenPaths).toEqual(['/prefix/openapi/v1/_catalog', '/prefix/openapi/v1/account'])
    } finally {
      await flushDeferred(ctx)
    }
  })

  it.skipIf(process.platform === 'win32')(
    'connects over http+unix:// with basePath and bypasses HTTP_PROXY',
    async () => {
      const sockDir = mkdtempSync(join(tmpdir(), 'difyctl-uds-'))
      extraDirs.push(sockDir)
      const socketPath = join(sockDir, 'proxy.sock')
      const seen: { url: string; host?: string; auth?: string }[] = []

      const server = createServer((req, res) => {
        seen.push({
          url: req.url ?? '',
          host: req.headers.host,
          auth: req.headers.authorization,
        })
        res.setHeader('content-type', 'application/json')
        if (req.url === '/difyctl/openapi/v1/_catalog') {
          res.end(CATALOG_FIXTURE)
          return
        }
        res.end(JSON.stringify({ ok: true }))
      })
      await new Promise<void>((resolve, reject) => {
        server.once('error', reject)
        server.listen(socketPath, () => {
          server.off('error', reject)
          extraServers.push(server)
          resolve()
        })
      })

      // Point HTTP_PROXY at an unreachable address to confirm UDS bypasses proxies.
      process.env.HTTP_PROXY = 'http://127.0.0.1:1'
      process.env.DIFY_SERVER = `http+unix://${encodeURIComponent(socketPath)}/difyctl`
      process.env.DIFY_TOKEN = 'tunnel_tok_123'

      const ctx = new Context()
      try {
        const res = await (await ctx.get(http)).request(account)
        expect(res.status).toBe(200)
        expect(seen).toEqual([
          { url: '/difyctl/openapi/v1/_catalog', host: 'localhost', auth: undefined },
          { url: '/difyctl/openapi/v1/account', host: 'localhost', auth: 'Bearer tunnel_tok_123' },
        ])
      } finally {
        await flushDeferred(ctx)
      }
    },
  )
})
