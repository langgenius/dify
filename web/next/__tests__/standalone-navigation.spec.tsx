import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useQueryState } from 'nuqs'
import { NuqsAdapter } from 'nuqs/adapters/react-router/v8'
import { Suspense, use, useEffect, useState } from 'react'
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
      await waitFor(() => {
        expect(screen.getByTestId('live-filter')).toHaveTextContent('rag')
      })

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

  it('preserves query parameters immediately on router.replace redirects and refreshes async routes on router.refresh()', async () => {
    const originalHref = window.location.href
    window.history.replaceState(null, '', '/app/wf-1/workflow')

    let capturedRedirectOnFirstSigninRender: string | null = 'unset'
    let renderCount = 0

    function ProtectedEntry() {
      const router = useRouter()
      return (
        <button
          type="button"
          onClick={() => router.replace('/signin?redirect_url=%2Fapp%2Fwf-1%2Fworkflow')}
        >
          Redirect to Signin
        </button>
      )
    }

    function SignInDestination() {
      const searchParams = useSearchParams()
      const router = useRouter()
      if (capturedRedirectOnFirstSigninRender === 'unset') {
        capturedRedirectOnFirstSigninRender = searchParams.get('redirect_url')
      }
      return (
        <div>
          <span data-testid="redirect-param">{searchParams.get('redirect_url') ?? 'missing'}</span>
          <button type="button" onClick={() => router.refresh()}>
            Refresh Route
          </button>
        </div>
      )
    }

    async function AsyncTemplatesBanner() {
      renderCount += 1
      return <div data-testid="async-count">count:{renderCount}</div>
    }

    const router = createBrowserRouter([
      {
        path: '/app/:appId/workflow',
        element: <ProtectedEntry />,
      },
      {
        path: '/signin',
        element: (
          <>
            <SignInDestination />
            <RoutePageAdapter component={AsyncTemplatesBanner} />
          </>
        ),
      },
    ])

    try {
      render(<RouterProvider router={router} />)
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Redirect to Signin' }))
        await Promise.resolve()
      })

      expect(screen.getByTestId('redirect-param')).toHaveTextContent('/app/wf-1/workflow')
      expect(capturedRedirectOnFirstSigninRender).toBe('/app/wf-1/workflow')
      await waitFor(() => {
        expect(screen.getByTestId('async-count')).toHaveTextContent('count:1')
      })

      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Refresh Route' }))
        await Promise.resolve()
      })
      await waitFor(() => {
        expect(screen.getByTestId('async-count')).toHaveTextContent('count:2')
      })
    } finally {
      window.history.replaceState(null, '', originalHref)
    }
  })

  it('does not clobber post-login redirect_url with "/" when the destination route suspends during transition', async () => {
    const originalHref = window.location.href
    window.history.replaceState(null, '', '/signin?redirect_url=%2Fapp%2Fwf-1%2Fworkflow')

    let resolveWorkflowQuery!: (label: string) => void
    const workflowQueryPromise = new Promise<string>((resolve) => {
      resolveWorkflowQuery = resolve
    })

    function SimulatedNormalForm() {
      const router = useRouter()
      const searchParams = useSearchParams()
      const [isLoggedIn, setIsLoggedIn] = useState(false)

      useEffect(() => {
        if (!isLoggedIn) return
        router.replace(searchParams.get('redirect_url') || '/')
      }, [isLoggedIn, router, searchParams])

      return (
        <button
          type="button"
          onClick={() => {
            router.replace(searchParams.get('redirect_url') || '/')
            setIsLoggedIn(true)
          }}
        >
          Submit Login
        </button>
      )
    }

    function SuspendingWorkflowEditor() {
      const label = use(workflowQueryPromise)
      return <button type="button">{label}</button>
    }

    const router = createBrowserRouter([
      {
        path: '/',
        element: <div data-testid="home-screen">Welcome Home</div>,
      },
      {
        path: '/signin',
        element: <SimulatedNormalForm />,
      },
      {
        path: '/app/:appId/workflow',
        element: (
          <Suspense fallback={<div>Loading workflow...</div>}>
            <SuspendingWorkflowEditor />
          </Suspense>
        ),
      },
    ])

    try {
      render(<RouterProvider router={router} />)
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Submit Login' }))
      })

      await act(async () => {
        resolveWorkflowQuery('Test Run')
      })

      expect(screen.queryByTestId('home-screen')).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Test Run' })).toBeInTheDocument()
    } finally {
      window.history.replaceState(null, '', originalHref)
    }
  })
})
