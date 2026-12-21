import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useQueryState } from 'nuqs'
import { NuqsAdapter } from 'nuqs/adapters/react-router/v8'
import { createBrowserRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { standaloneMarketplaceClient } from '@/app/components/plugins/marketplace/standalone/client'
import { RoutePageAdapter } from '@/app/router-helpers'
import Link from '../link'
import { usePathname, useRouter, useSearchParams } from '../navigation'

function RouterProbe() {
  const router = useRouter()
  return (
    <div>
      <button type="button" onClick={() => router.replace('/plugins?q=agent', { scroll: false })}>
        Replace
      </button>
      <button type="button" onClick={() => router.push('/plugins/detail')}>
        Push
      </button>
      <Link href="/plugins/card">Card Link</Link>
      <Link href="/plugins/replaced" replace>
        Replace Link
      </Link>
    </div>
  )
}

describe('standalone navigation outside React Router', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
  })

  it('delegates useRouter and Link navigation to StandaloneRouterProvider when supplied', async () => {
    const user = userEvent.setup()
    const push = vi.fn()
    const replace = vi.fn()
    const { StandaloneRouterProvider } = standaloneMarketplaceClient

    render(
      <StandaloneRouterProvider router={{ push, replace }}>
        <RouterProbe />
      </StandaloneRouterProvider>,
    )

    await user.click(screen.getByRole('button', { name: 'Replace' }))
    expect(replace).toHaveBeenCalledWith('/plugins?q=agent', { scroll: false })

    await user.click(screen.getByRole('button', { name: 'Push' }))
    expect(push).toHaveBeenCalledWith('/plugins/detail', undefined)

    await user.click(screen.getByRole('link', { name: 'Card Link' }))
    expect(push).toHaveBeenCalledWith('/plugins/card', { scroll: undefined })

    await user.click(screen.getByRole('link', { name: 'Replace Link' }))
    expect(replace).toHaveBeenCalledWith('/plugins/replaced', { scroll: undefined })
  })

  it('falls back to document location navigation in standalone production hosts without a router', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    const user = userEvent.setup()
    const assignSpy = vi.spyOn(window.location, 'assign').mockImplementation(() => {})
    const replaceSpy = vi.spyOn(window.location, 'replace').mockImplementation(() => {})

    render(<RouterProbe />)

    await user.click(screen.getByRole('button', { name: 'Replace' }))
    expect(replaceSpy).toHaveBeenCalledWith('/plugins?q=agent')

    await user.click(screen.getByRole('button', { name: 'Push' }))
    expect(assignSpy).toHaveBeenCalledWith('/plugins/detail')

    await user.click(screen.getByRole('link', { name: 'Replace Link' }))
    expect(replaceSpy).toHaveBeenCalledWith('/plugins/replaced')
  })

  it('observes native history.replaceState pathname updates and shallow nuqs query updates inside React Router', async () => {
    const user = userEvent.setup()
    const originalHref = window.location.href
    window.history.replaceState(null, '', '/integrations/provider')

    function LiveRouteProbe() {
      const pathname = usePathname()
      const searchParams = useSearchParams()
      const [, setFilter] = useQueryState('filter')
      return (
        <div>
          <span data-testid="live-pathname">{pathname}</span>
          <span data-testid="live-filter">{searchParams.get('filter') ?? 'none'}</span>
          <button type="button" onClick={() => void setFilter('rag')}>
            Set Shallow Filter
          </button>
        </div>
      )
    }

    const router = createBrowserRouter([
      {
        path: '*',
        element: (
          <NuqsAdapter>
            <LiveRouteProbe />
          </NuqsAdapter>
        ),
      },
    ])

    try {
      render(<RouterProvider router={router} />)
      expect(screen.getByTestId('live-pathname')).toHaveTextContent('/integrations/provider')
      expect(screen.getByTestId('live-filter')).toHaveTextContent('none')

      await user.click(screen.getByRole('button', { name: 'Set Shallow Filter' }))
      expect(screen.getByTestId('live-filter')).toHaveTextContent('rag')

      act(() => {
        window.history.replaceState(null, '', '/integrations/builtin?filter=rag')
      })
      expect(screen.getByTestId('live-pathname')).toHaveTextContent('/integrations/builtin')
      expect(screen.getByTestId('live-filter')).toHaveTextContent('rag')
    } finally {
      window.history.replaceState(null, '', originalHref)
    }
  })

  it('caches async route page promises above Suspense without re-invoking on suspend', async () => {
    let resolvePage!: (node: React.ReactNode) => void
    const onInvoke = vi.fn()
    async function AsyncPage() {
      onInvoke()
      return await new Promise<React.ReactNode>((resolve) => {
        resolvePage = resolve
      })
    }

    const router = createBrowserRouter([
      {
        path: '*',
        element: <RoutePageAdapter component={AsyncPage} />,
      },
    ])

    await act(async () => {
      render(<RouterProvider router={router} />)
    })
    expect(onInvoke).toHaveBeenCalledTimes(1)

    await act(async () => {
      resolvePage(<div>Installed Ready</div>)
    })

    expect(screen.getByText('Installed Ready')).toBeInTheDocument()
    expect(onInvoke).toHaveBeenCalledTimes(1)
  })
})
