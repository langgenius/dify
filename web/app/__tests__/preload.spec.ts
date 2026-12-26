// @vitest-environment node

import type { ComponentType } from 'react'
import { lazyDetailSidebarHandle } from '../routes/handle'
import { preloadRouteCode, setPreloadableRoutes } from '../routes/preload'

const StubComponent: ComponentType = () => null

describe('preloadRouteCode', () => {
  const layout = vi.fn<() => Promise<ComponentType>>(async () => StubComponent)
  const page = vi.fn<() => Promise<ComponentType>>(async () => StubComponent)
  const otherPage = vi.fn(async () => ({}))
  const detailSidebar = vi.fn<() => Promise<ComponentType>>(async () => StubComponent)

  beforeEach(() => {
    vi.clearAllMocks()
    setPreloadableRoutes([
      {
        path: 'app/:appId',
        lazy: {
          Component: layout,
          handle: lazyDetailSidebarHandle(detailSidebar, { startup: { shell: 'detail' } }),
        },
        children: [
          {
            path: 'workflow',
            lazy: { Component: page },
          },
          { path: 'logs', lazy: otherPage },
        ],
      },
    ])
  })

  it('downloads the page, layouts, and lazy detail sidebar around it, but no other page', () => {
    preloadRouteCode('/app/1/workflow?tab=run#node')

    expect(layout).toHaveBeenCalledOnce()
    expect(page).toHaveBeenCalledOnce()
    expect(detailSidebar).toHaveBeenCalledOnce()
    expect(otherPage).not.toHaveBeenCalled()
  })

  it.each(['https://example.com/app/1/workflow', '//example.com/app/1/workflow', '/unknown'])(
    'ignores %s',
    (href) => {
      preloadRouteCode(href)

      expect(layout).not.toHaveBeenCalled()
      expect(detailSidebar).not.toHaveBeenCalled()
    },
  )

  it('leaves a failed download to the navigation', async () => {
    page.mockRejectedValueOnce(new Error('Failed to fetch dynamically imported module'))
    detailSidebar.mockRejectedValueOnce(new Error('Failed to fetch sidebar'))

    preloadRouteCode('/app/1/workflow')
    await new Promise((resolve) => setTimeout(resolve))

    // An unhandled rejection would fail this test.
    expect(page).toHaveBeenCalledOnce()
    expect(detailSidebar).toHaveBeenCalledOnce()
  })
})
