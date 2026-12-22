import type { ReactNode } from 'react'
import type { Navigator, To } from 'react-router'
import type { Mock } from 'vite-plus/test'
import type { NavigateOptions } from '@/next/navigation-context'
import { useSyncExternalStore } from 'react'
import { createPath, Route, Router, Routes } from 'react-router'
import { vi } from 'vite-plus/test'

type RouteParams = Record<string, string | string[]>

type TestNavigationOptions = {
  /** The current URL, such as `/apps?tag=workflow`. Defaults to `/`. */
  url?: string
  /**
   * Dynamic route params returned by `useParams`. Every value has to appear in the URL, as it does
   * in the app: `{ token: 'abc' }` for `/chat/abc`, or an array for a trailing catch-all.
   */
  params?: RouteParams
}

type Navigate = (href: string, options?: NavigateOptions) => void
type NavigateSpy = Mock<Navigate>

export type TestNavigation = {
  /**
   * Records every navigation from `useRouter`, `<Link>` and `<Navigate>` with its resolved URL. A
   * navigation within the current pathname updates the URL, as the mounted page stays active; one to
   * another pathname does not replace the isolated test component.
   */
  router: {
    push: NavigateSpy
    replace: NavigateSpy
    back: Mock<() => void>
    forward: Mock<() => void>
  }
  /** Runs the real `@/next/navigation` hooks and `<Link>` on React Router. */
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

let locationCount = 0

/** Derives the route pattern, such as `/chat/:token`, that yields `params` for `pathname`. */
function getRoutePath(pathname: string, params: RouteParams) {
  const segments = pathname.split('/')
  for (const [name, value] of Object.entries(params)) {
    if (Array.isArray(value)) {
      segments.splice(segments.length - value.length, value.length, '*')
      continue
    }
    const index = segments.findIndex((segment) => decodeURIComponent(segment) === value)
    if (index === -1) throw new Error(`Route param ${name}=${value} is missing from ${pathname}`)
    segments[index] = `:${name}`
  }
  return segments.join('/')
}

/**
 * Real `useRouter`, `usePathname`, `useSearchParams` and `useParams` for component tests.
 * Each call returns an isolated router; render the component inside its `NavigationProvider`.
 */
export function createTestNavigation({
  url: initialUrl = '/',
  params: initialParams = {},
}: TestNavigationOptions = {}): TestNavigation {
  const createSnapshot = (url: URL, params: RouteParams) => ({
    url,
    params,
    path: getRoutePath(url.pathname, params),
    location: {
      pathname: url.pathname,
      search: url.search,
      hash: url.hash,
      key: `test-${(locationCount += 1)}`,
    },
  })
  let snapshot = createSnapshot(new URL(initialUrl, ORIGIN), initialParams)
  const listeners = new Set<() => void>()

  const navigate: TestNavigation['navigate'] = (href, options) => {
    snapshot = createSnapshot(new URL(href, snapshot.url), options?.params ?? snapshot.params)
    listeners.forEach((listener) => listener())
  }

  const followSameRoute = (href: string) => {
    if (new URL(href, snapshot.url).pathname === snapshot.url.pathname) navigate(href)
  }

  const router: TestNavigation['router'] = {
    push: vi.fn<Navigate>(followSameRoute),
    replace: vi.fn<Navigate>(followSameRoute),
    back: vi.fn(),
    forward: vi.fn(),
  }

  const toHref = (to: To) => (typeof to === 'string' ? to : createPath(to))
  const record =
    (spy: NavigateSpy): Navigator['push'] =>
    (to, _state, options) => {
      if (options?.preventScrollReset) spy(toHref(to), { scroll: false })
      else spy(toHref(to))
    }
  const navigator: Navigator = {
    createHref: toHref,
    push: record(router.push),
    replace: record(router.replace),
    go: (delta) => (delta < 0 ? router.back() : router.forward()),
  }

  const subscribe = (listener: () => void) => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  }

  function NavigationProvider({ children }: { children: ReactNode }) {
    const { location, path } = useSyncExternalStore(
      subscribe,
      () => snapshot,
      () => snapshot,
    )
    return (
      <Router location={location} navigator={navigator}>
        <Routes>
          <Route path={path} element={children} />
        </Routes>
      </Router>
    )
  }

  return {
    router,
    NavigationProvider,
    url: () => `${snapshot.url.pathname}${snapshot.url.search}`,
    navigate,
  }
}
