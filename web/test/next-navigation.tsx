import type { ReactNode } from 'react'
import type { Mock } from 'vite-plus/test'
import type { AppRouterInstance } from '@/next/navigation-context'
import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react'
import { MemoryRouter, useLocation, useNavigate } from 'react-router'
import { vi } from 'vite-plus/test'
import { ReadonlyURLSearchParams, TestNavigationContext } from '@/next/navigation-context'

type RouteParams = Record<string, string | string[]>

type TestNavigationOptions = {
  /** The current URL, such as `/apps?tag=workflow`. Defaults to `/`. */
  url?: string
  /** Dynamic route params returned by `useParams`. */
  params?: RouteParams
  /**
   * Active child segments below the rendering layout, read by `useSelectedLayoutSegment(s)`,
   * such as `['logs']` for a link inside the app detail layout at `/app/app-1/logs`.
   */
  segments?: string[]
}

type NavigateSpy = Mock<AppRouterInstance['push']>

type TestRouter = Omit<AppRouterInstance, 'push' | 'replace'> & {
  push: NavigateSpy
  replace: NavigateSpy
  back: Mock<() => void>
  forward: Mock<() => void>
  refresh: Mock<() => void>
  prefetch: Mock<AppRouterInstance['prefetch']>
}

export type TestNavigation = {
  /**
   * Records every navigation. A navigation within the current pathname updates the URL, as the
   * mounted page stays active; one to another pathname does not replace the isolated test component.
   */
  router: TestRouter
  /** Provides real React Router and `@/next/navigation` contexts without module mocking. */
  NavigationProvider: (props: { children: ReactNode }) => ReactNode
  /** The current URL, as `pathname + search`. */
  url: () => string
  /**
   * Moves the current URL, as a route update to the mounted page (back button, a parent link).
   * Pass `params` when the update changes dynamic route params, such as `/form/[token]`.
   */
  navigate: (url: string, options?: { params?: RouteParams }) => void
}

const ORIGIN = 'http://test.local'

/**
 * Real `useRouter`, `usePathname`, `useSearchParams` and `useParams` for component tests.
 * Each call returns an isolated router; render the component inside its `NavigationProvider`.
 */
export function createTestNavigation({
  url: initialUrl = '/',
  params: initialParams = {},
  segments: initialSegments = [],
}: TestNavigationOptions = {}): TestNavigation {
  let current = new URL(initialUrl, ORIGIN)
  let externalRevision = 0
  let snapshot = {
    pathname: current.pathname,
    search: current.search,
    searchParams: new ReadonlyURLSearchParams(current.search),
    params: initialParams,
    segments: initialSegments,
    externalRevision,
  }
  const listeners = new Set<() => void>()

  const navigate: TestNavigation['navigate'] = (href, options) => {
    current = new URL(href, current)
    externalRevision += 1
    snapshot = {
      pathname: current.pathname,
      search: current.search,
      searchParams: new ReadonlyURLSearchParams(current.search),
      params: options?.params ?? snapshot.params,
      segments: snapshot.segments,
      externalRevision,
    }
    listeners.forEach((listener) => listener())
  }

  const followSameRoute = (href: string) => {
    if (new URL(href, current).pathname === current.pathname) navigate(href)
  }

  const subscribe = (listener: () => void) => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  }

  const router: TestRouter = {
    push: vi.fn<AppRouterInstance['push']>(followSameRoute),
    replace: vi.fn<AppRouterInstance['replace']>(followSameRoute),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn<AppRouterInstance['prefetch']>(),
  }

  function RouterSync({ children }: { children: ReactNode }) {
    const state = useSyncExternalStore(
      subscribe,
      () => snapshot,
      () => snapshot,
    )
    const rrLocation = useLocation()
    const rrNavigate = useNavigate()

    const syncedExternalRevisionRef = useRef(state.externalRevision)
    const pendingRouterTargetRef = useRef<string | null>(null)

    // Keep MemoryRouter synchronized when `navigation.navigate(...)` or `router.push(...)` runs.
    useEffect(() => {
      if (syncedExternalRevisionRef.current === state.externalRevision) return
      syncedExternalRevisionRef.current = state.externalRevision
      const target = `${state.pathname}${state.search}`
      const actual = `${rrLocation.pathname}${rrLocation.search}`
      if (target !== actual) {
        pendingRouterTargetRef.current = target
        void rrNavigate(target, { replace: true })
      }
    }, [
      rrLocation.pathname,
      rrLocation.search,
      rrNavigate,
      state.externalRevision,
      state.pathname,
      state.search,
    ])

    // Keep snapshot synchronized when `nuqs` or `<Link>` updates MemoryRouter via `useNavigate`.
    useEffect(() => {
      const actualUrl = `${rrLocation.pathname}${rrLocation.search}`
      if (pendingRouterTargetRef.current !== null) {
        if (actualUrl === pendingRouterTargetRef.current) {
          pendingRouterTargetRef.current = null
        }
        return
      }
      const expectedUrl = `${current.pathname}${current.search}`
      if (actualUrl !== expectedUrl) {
        current = new URL(actualUrl, ORIGIN)
        snapshot = {
          ...snapshot,
          pathname: current.pathname,
          search: current.search,
          searchParams: new ReadonlyURLSearchParams(current.search),
        }
        listeners.forEach((listener) => listener())
      }
    }, [rrLocation.pathname, rrLocation.search])

    const ctxValue = useMemo(
      () => ({
        router,
        pathname: state.pathname,
        searchParams: state.searchParams,
        params: state.params,
        segments: state.segments,
      }),
      [state.params, state.pathname, state.searchParams, state.segments],
    )

    return <TestNavigationContext value={ctxValue}>{children}</TestNavigationContext>
  }

  function NavigationProvider({ children }: { children: ReactNode }) {
    return (
      <MemoryRouter initialEntries={[`${current.pathname}${current.search}`]}>
        <RouterSync>{children}</RouterSync>
      </MemoryRouter>
    )
  }

  return {
    router,
    NavigationProvider,
    url: () => `${current.pathname}${current.search}`,
    navigate,
  }
}
