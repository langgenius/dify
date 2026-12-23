import { preloadRouteCode, setPreloadableRoutes } from '../route-code'

describe('preloadRouteCode', () => {
  const layout = vi.fn(async () => ({}))
  const page = vi.fn(async () => ({}))
  const otherPage = vi.fn(async () => ({}))

  beforeEach(() => {
    vi.clearAllMocks()
    setPreloadableRoutes([
      {
        path: 'app/:appId',
        lazy: layout,
        children: [
          { path: 'workflow', lazy: page },
          { path: 'logs', lazy: otherPage },
        ],
      },
    ])
  })

  it('downloads the page and the layouts around it, but no other page', () => {
    preloadRouteCode('/app/1/workflow?tab=run#node')

    expect(layout).toHaveBeenCalledOnce()
    expect(page).toHaveBeenCalledOnce()
    expect(otherPage).not.toHaveBeenCalled()
  })

  it.each(['https://example.com/app/1/workflow', '//example.com/app/1/workflow', '/unknown'])(
    'ignores %s',
    (href) => {
      preloadRouteCode(href)

      expect(layout).not.toHaveBeenCalled()
    },
  )

  it('leaves a failed download to the navigation', async () => {
    page.mockRejectedValueOnce(new Error('Failed to fetch dynamically imported module'))

    preloadRouteCode('/app/1/workflow')
    await new Promise((resolve) => setTimeout(resolve))

    // An unhandled rejection would fail this test.
    expect(page).toHaveBeenCalledOnce()
  })
})
