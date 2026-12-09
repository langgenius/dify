// @vitest-environment node

import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { GET as refreshSession } from '@/app/auth/refresh/route'
import * as consoleServer from '@/service/console/server'
import { GET } from '../route'

vi.mock('server-only', () => ({}))

vi.mock('@/config', () => ({
  API_PREFIX: 'https://dify.example/console/api',
  CSRF_COOKIE_NAME: () => 'csrf_token',
  CSRF_HEADER_NAME: 'X-CSRF-Token',
}))

vi.mock('@/config/server', () => ({
  SERVER_CONSOLE_API_PREFIX: 'http://api.internal:5001/console/api',
}))

vi.mock('@/utils/var', () => ({ basePath: '/dify' }))

const ids = {
  workspaceId: 'cc92669f-d4ce-4799-8cc3-6ec9eed35c35',
  appId: '7e1a04c1-db70-4b2c-8339-a0059a999bc1',
  taskId: '01929139-f338-7ee9-9a54-0f37d0271ab4',
}
const params = { ...ids, kind: 'workflow' }
const origin = 'https://dify.example'
const downloadPath = `/dify/log-exports/${ids.workspaceId}/${params.kind}/${ids.appId}/${ids.taskId}`
const automaticDownloadPath = `${downloadPath}?auto_download=1`
const cookie = 'access_token=access; refresh_token=refresh'

const createRequest = (path = downloadPath, session = cookie) =>
  new Request(new URL(path, origin), { headers: { cookie: session } })
const createAutomaticRequest = () =>
  new Request(new URL(automaticDownloadPath, origin), {
    headers: { cookie, 'Sec-Fetch-Dest': 'iframe' },
  })

afterEach(() => vi.unstubAllGlobals())

describe('log export download route', () => {
  it.each([
    ['conversation', `/apps/${ids.appId}/conversation-log-exports`],
    ['workflow', `/apps/${ids.appId}/workflow-log-exports`],
    ['agent', `/agent/${ids.appId}/log-exports`],
  ])('redirects %s exports to signed storage without fetching the file', async (kind, filePath) => {
    const location = 'https://storage.example/logs.csv?signature=signed'
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(null, {
        status: 302,
        headers: { Location: location },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const request = createRequest(downloadPath.replace('/workflow/', `/${kind}/`))

    const response = await GET(request, { params: Promise.resolve({ ...params, kind }) })

    expect(fetchMock).toHaveBeenCalledExactlyOnceWith(
      `http://api.internal:5001/console/api${filePath}/${ids.taskId}/file?workspace_id=${ids.workspaceId}`,
      expect.objectContaining({ cache: 'no-store', redirect: 'manual', signal: request.signal }),
    )
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get('cookie')).toBe(cookie)
    expect(response.status).toBe(302)
    expect(response.headers.get('location')).toBe(location)
    expect(response.headers.get('cache-control')).toBe('no-store')
    expect(response.body).toBeNull()
  })

  it.each([
    { mode: 'with Fetch Metadata', request: createAutomaticRequest },
    {
      mode: 'over HTTP without Fetch Metadata',
      request: () => createRequest(new URL(automaticDownloadPath, 'http://dify.local').href),
    },
  ])('streams an automatic CSV download $mode', async ({ request }) => {
    const csv = 'query,answer\nhello,world\n'
    const upstream = new Response(csv, {
      headers: {
        'Content-Type': 'text/csv; charset=utf-8',
        'Content-Disposition': 'attachment; filename="logs.csv"',
      },
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(upstream))

    const response = await GET(request(), {
      params: Promise.resolve(params),
    })

    expect(response.status).toBe(200)
    expect(response.headers.get('content-type')).toBe('text/csv; charset=utf-8')
    expect(response.headers.get('content-disposition')).toBe('attachment; filename="logs.csv"')
    expect(response.headers.get('cache-control')).toBe('no-store')
    expect(response.headers.get('x-frame-options')).toBe('SAMEORIGIN')
    expect(response.headers.get('content-security-policy')).toContain("frame-ancestors 'self'")
    expect(response.body).toBe(upstream.body)
    expect(await response.text()).toBe(csv)
  })

  it('resumes the same download after refreshing an expired session', async () => {
    const location = 'https://storage.example/logs.csv?signature=signed'
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(
        new Response(null, {
          headers: { 'Set-Cookie': 'access_token=fresh; Path=/; HttpOnly' },
        }),
      )
      .mockResolvedValueOnce(new Response(null, { status: 302, headers: { Location: location } }))
    vi.stubGlobal('fetch', fetchMock)

    const refreshRedirect = await GET(createRequest(), { params: Promise.resolve(params) })
    expect(refreshRedirect.status).toBe(303)
    expect(refreshRedirect.headers.get('cache-control')).toBe('no-store')
    const refreshUrl = new URL(refreshRedirect.headers.get('location') ?? '', origin)
    expect(refreshUrl.pathname).toBe('/dify/auth/refresh')
    expect(refreshUrl.searchParams.get('redirect_url')).toBe(`${downloadPath}?auth_retry=1`)

    const resumed = await refreshSession(createRequest(refreshUrl.href))
    expect(resumed.status).toBe(303)
    expect(resumed.headers.get('location')).toBe(`${downloadPath}?auth_retry=1`)
    expect(resumed.headers.get('set-cookie')).toBe('access_token=fresh; Path=/; HttpOnly')

    const response = await GET(
      createRequest(resumed.headers.get('location') ?? '', 'access_token=fresh'),
      {
        params: Promise.resolve(params),
      },
    )
    expect(response.status).toBe(302)
    expect(response.headers.get('location')).toBe(location)
  })

  it('keeps the download callback when the visitor needs to sign in', async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({}, { status: 401 }))
    vi.stubGlobal('fetch', fetchMock)

    const response = await GET(new Request(new URL(downloadPath, origin)), {
      params: Promise.resolve(params),
    })
    const refreshUrl = new URL(response.headers.get('location') ?? '', origin)
    const signin = await refreshSession(new Request(refreshUrl))
    const signinUrl = new URL(signin.headers.get('location') ?? '', origin)

    expect(signin.status).toBe(303)
    expect(signinUrl.pathname).toBe('/dify/signin')
    expect(signinUrl.searchParams.get('redirect_url')).toBe(`${downloadPath}?auth_retry=1`)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('redirects to sign-in when upstream still returns 401 after auth_retry', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({}, { status: 401 })))

    const response = await GET(createRequest(`${downloadPath}?auth_retry=1`), {
      params: Promise.resolve(params),
    })

    expect(response.status).toBe(303)
    expect(response.headers.get('cache-control')).toBe('no-store')
    const signinUrl = new URL(response.headers.get('location') ?? '', origin)
    expect(signinUrl.pathname).toBe('/dify/signin')
    expect(signinUrl.searchParams.get('redirect_url')).toBe(downloadPath)
  })

  it.each([
    ['conversation', 404, `/dify/app/${ids.appId}/logs?export_download_error=expired`],
    ['workflow', 409, `/dify/app/${ids.appId}/logs?export_download_error=not_ready`],
    ['workflow', 403, `/dify/app/${ids.appId}/logs?export_download_error=forbidden`],
    ['workflow', 500, `/dify/app/${ids.appId}/logs?export_download_error=failed`],
    ['agent', 404, `/dify/agents/${ids.appId}/logs?export_download_error=expired`],
  ])(
    'redirects %s %i download errors to the Logs page with an error code',
    async (kind, status, expectedLocation) => {
      vi.stubGlobal(
        'fetch',
        vi.fn().mockResolvedValue(Response.json({ message: 'Download unavailable' }, { status })),
      )

      const response = await GET(createRequest(downloadPath.replace('/workflow/', `/${kind}/`)), {
        params: Promise.resolve({ ...params, kind }),
      })

      expect(response.status).toBe(303)
      expect(response.headers.get('location')).toBe(expectedLocation)
      expect(response.headers.get('cache-control')).toBe('no-store')
      expect(response.body).toBeNull()
    },
  )

  it.each([401, 404, 500])(
    'leaves the progress dialog open when an automatic download receives %i',
    async (status) => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status })))

      const response = await GET(createAutomaticRequest(), {
        params: Promise.resolve(params),
      })

      expect(response.status).toBe(204)
      expect(response.headers.get('location')).toBeNull()
      expect(response.headers.get('cache-control')).toBe('no-store')
      expect(response.body).toBeNull()
    },
  )

  it.each([
    { mode: 'manual', request: createRequest, status: 502 },
    { mode: 'automatic', request: createAutomaticRequest, status: 204 },
  ])(
    'returns $status when the $mode download request to the API fails',
    async ({ request, status }) => {
      vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network down')))

      const response = await GET(request(), { params: Promise.resolve(params) })

      expect(response.status).toBe(status)
      expect(response.headers.get('cache-control')).toBe('no-store')
    },
  )

  it('loads signed storage in an isolated frame for an automatic download', async () => {
    const location = 'https://storage.example/logs.csv?signature=signed&expires=20'
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(new Response(null, { status: 307, headers: { Location: location } })),
    )

    const response = await GET(createAutomaticRequest(), {
      params: Promise.resolve(params),
    })

    expect(response.status).toBe(200)
    expect(response.headers.get('location')).toBeNull()
    expect(response.headers.get('content-type')).toBe('text/html; charset=utf-8')
    expect(response.headers.get('content-security-policy')).toBe(
      "default-src 'none'; frame-ancestors 'self'; frame-src https://storage.example",
    )
    expect(response.headers.get('x-frame-options')).toBe('SAMEORIGIN')
    expect(response.headers.get('referrer-policy')).toBe('no-referrer')
    expect(response.headers.get('x-content-type-options')).toBe('nosniff')
    expect(await response.text()).toMatch(
      /<iframe[^>]*sandbox="allow-downloads"[^>]*src="https:\/\/storage\.example\/logs\.csv\?signature=signed&amp;expires=20"/,
    )
  })

  it('rejects an unsupported storage redirect in an automatic frame', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          new Response(null, { status: 302, headers: { Location: 'data:text/html,test' } }),
        ),
    )

    const response = await GET(createAutomaticRequest(), { params: Promise.resolve(params) })

    expect(response.status).toBe(204)
    expect(response.headers.get('location')).toBeNull()
  })

  it('does not start an automatic download from a top-level page request', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)

    const request = new Request(new URL(automaticDownloadPath, origin), {
      headers: { cookie, 'Sec-Fetch-Dest': 'document' },
    })
    const response = await GET(request, {
      params: Promise.resolve(params),
    })

    expect(response.status).toBe(204)
    expect(response.headers.get('location')).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('returns 502 when upstream 302 omits Location', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 302 })))

    const response = await GET(createRequest(), { params: Promise.resolve(params) })

    expect(response.status).toBe(502)
    expect(response.headers.get('cache-control')).toBe('no-store')
  })

  it('returns 502 when the server console API URL cannot be resolved', async () => {
    const resolveSpy = vi.spyOn(consoleServer, 'resolveServerConsoleApiUrl').mockReturnValue(null)
    try {
      const response = await GET(createRequest(), { params: Promise.resolve(params) })

      expect(response.status).toBe(502)
      expect(response.headers.get('cache-control')).toBe('no-store')
    } finally {
      resolveSpy.mockRestore()
    }
  })

  it.each(['workspaceId', 'kind', 'appId', 'taskId'] as const)(
    'rejects an invalid %s before contacting the API',
    async (key) => {
      const fetchMock = vi.fn()
      vi.stubGlobal('fetch', fetchMock)

      const response = await GET(createRequest(), {
        params: Promise.resolve({ ...params, [key]: 'invalid' }),
      })

      expect(response.status).toBe(404)
      expect(fetchMock).not.toHaveBeenCalled()
    },
  )
})
