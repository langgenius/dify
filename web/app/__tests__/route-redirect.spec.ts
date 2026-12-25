import type { RouteObject } from 'react-router'
import { createBrowserRouter, matchRoutes } from 'react-router'
import { MARKETPLACE_API_PREFIX } from '@/features/marketplace/api'
import { appRoutes } from '../routes/router'

vi.mock('@/service/client-error', () => ({
  reportClientError: vi.fn(),
}))

/** Runs the app's own route for `url`, with an empty page at every other URL. */
function createRouter(
  url: string,
  { basename = '/', loader }: { basename?: string; loader?: () => null } = {},
) {
  const matches = matchRoutes(appRoutes, url)!
  const { middleware } = matches.at(-1)!.route
  const path = matches
    .map(({ route }) => route.path)
    .filter(Boolean)
    .join('/')
  const routes: RouteObject[] = [
    {
      path: '/',
      loader: loader ?? (() => null),
      children: [
        { path: path.replace(/^\/+/, ''), middleware },
        { path: '*', element: null },
      ],
    },
  ]
  const router = createBrowserRouter(routes, { basename })
  onTestFinished(() => {
    router.dispose()
    window.history.replaceState(null, '', '/')
  })
  return router
}

const currentUrl = () => window.location.pathname + window.location.search

async function visit(url: string) {
  window.history.replaceState(null, '', url)
  const router = createRouter(url)
  await vi.waitFor(() => expect(router.state.initialized).toBe(true))
  return currentUrl()
}

it.each([
  [
    '/account/knowledge-agent/authorize?client_id=dfokc_1&state=s-1',
    '/account/mcp/authorize?client_id=dfokc_1&state=s-1',
  ],
  ['/forgot-password', '/reset-password'],
  [
    '/forgot-password?email=a%2Bb%40example.com&tag=x&tag=y',
    '/reset-password?email=a%2Bb%40example.com&tag=x&tag=y',
  ],
  ['/explore/installed/installed-1', '/installed/installed-1'],
  ['/snippets/snippet-1', '/snippets/snippet-1/orchestrate'],
  ['/agents/agent-1', '/agents/agent-1/configure'],
  ['/agents/%E4%BD%A0', '/agents/%E4%BD%A0/configure'],
  ['/tools', '/integrations/tools/built-in'],
  ['/tools?category=mcp&q=search', '/integrations/tools/mcp?q=search'],
  ['/plugins', '/integrations'],
])('redirects %s to %s', async (url, destination) => {
  await expect(visit(url)).resolves.toBe(destination)
})

describe('history', () => {
  it.each(['/forgot-password', '/forgot-password?', '/forgot-password#top'])(
    'leaves %s out when the visit starts there, so that Back does not return to it',
    async (url) => {
      window.history.replaceState(null, '', url)
      const entries = window.history.length

      await visit(url)

      expect(currentUrl()).toBe('/reset-password')
      expect(window.history.length).toBe(entries)
    },
  )

  it('leaves the old URL out below a base path', async () => {
    window.history.replaceState(null, '', '/console/forgot-password?email=a')
    const entries = window.history.length
    const router = createRouter('/forgot-password', { basename: '/console' })
    await vi.waitFor(() => expect(router.state.initialized).toBe(true))

    expect(currentUrl()).toBe('/console/reset-password?email=a')
    expect(window.history.length).toBe(entries)
  })

  it('returns to the page whose link was followed', async () => {
    window.history.replaceState(null, '', '/apps')
    const router = createRouter('/tools')
    await router.navigate('/tools')
    expect(currentUrl()).toBe('/integrations/tools/built-in')

    window.history.back()

    await vi.waitFor(() => expect(currentUrl()).toBe('/apps'))
  })
})

it('runs the loaders once, for the destination', async () => {
  window.history.replaceState(null, '', '/forgot-password')
  const loader = vi.fn(() => null)
  const router = createRouter('/forgot-password', { loader })
  await vi.waitFor(() => expect(router.state.initialized).toBe(true))

  expect(currentUrl()).toBe('/reset-password')
  expect(loader).toHaveBeenCalledOnce()
})

describe('plugin install links', () => {
  const fetchMarketplace = vi.fn()

  beforeEach(() => {
    fetchMarketplace.mockReset()
    vi.stubGlobal('fetch', fetchMarketplace)
  })

  afterEach(() => vi.unstubAllGlobals())

  const visitInstallLink = (packageId: string) =>
    visit(`/plugins?${new URLSearchParams({ 'package-ids': JSON.stringify([packageId]) })}`)

  it.each([
    ['langgenius/example-tool', '/plugins/langgenius/example-tool'],
    [
      'langgenius/example-tool:1.0.0@checksum',
      '/plugins/identifier?unique_identifier=langgenius%2Fexample-tool%3A1.0.0%40checksum',
    ],
  ])('opens the category of %s', async (packageId, endpoint) => {
    fetchMarketplace.mockResolvedValue(
      Response.json({ data: { plugin: { category: 'tool' }, version: { version: '1.0.0' } } }),
    )

    await expect(visitInstallLink(packageId)).resolves.toBe(
      `/integrations/tools/built-in?package-ids=${encodeURIComponent(JSON.stringify([packageId]))}`,
    )
    expect(fetchMarketplace).toHaveBeenCalledOnce()
    const [request, init] = fetchMarketplace.mock.calls[0]! as [Request, RequestInit]
    expect(request.url).toBe(`${MARKETPLACE_API_PREFIX}${endpoint}`)
    expect(init.cache).toBe('no-store')
  })

  it.each([
    ['fails', () => Promise.resolve(new Response(null, { status: 500 }))],
    ['rejects', () => Promise.reject(new Error('Marketplace unavailable'))],
  ])('opens the integrations when the category request %s', async (_, respond) => {
    fetchMarketplace.mockImplementation(respond)

    await expect(visitInstallLink('langgenius/example-tool')).resolves.toBe('/integrations')
  })
})
