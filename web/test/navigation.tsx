import type { ReactElement, ReactNode } from 'react'
import type { NavigateOptions, Navigator, To } from 'react-router'
import type { Mock } from 'vite-plus/test'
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

type Navigate = (href: string, options?: Pick<NavigateOptions, 'preventScrollReset'>) => void
type NavigateSpy = Mock<Navigate>

export type TestNavigation = {
  /**
   * Records every navigation from `useNavigate`, `<Link>` and `<Navigate>` with its resolved URL. A
   * navigation within the current pathname updates the URL, as the mounted page stays active; one to
   * another pathname does not replace the isolated test component.
   */
  router: {
    push: NavigateSpy
    replace: NavigateSpy
    back: Mock<() => void>
    forward: Mock<() => void>
  }
  /** Runs the real React Router hooks and `<Link>`. */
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
 * Real React Router hooks and links for component tests.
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
      if (options?.preventScrollReset) spy(toHref(to), { preventScrollReset: true })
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

/**
 * Runs a suite's render helper, and its rerenders, inside a real router. Pass the suite's
 * `createTestNavigation` when it sets the URL or asserts navigation; otherwise every render gets
 * its own router at `/`.
 */
export function createRouterTestRenderer<Options extends unknown[], Result>(
  renderOwner: (ui: ReactElement, ...options: Options) => Result,
  navigation?: Pick<TestNavigation, 'NavigationProvider'>,
) {
  return (ui: ReactNode, ...options: Options): Result => {
    const { NavigationProvider } = navigation ?? createTestNavigation()
    const wrap = (element: ReactNode) => <NavigationProvider>{element}</NavigationProvider>
    const rendered = renderOwner(wrap(ui), ...options)
    if (!hasRerender(rendered)) return rendered
    return { ...rendered, rerender: (element: ReactNode) => rendered.rerender(wrap(element)) }
  }
}

/**
 * Puts a real router inside a suite's provider wrapper, for `renderHook`. Pass the suite's
 * `createTestNavigation` when it sets the URL or asserts navigation.
 */
export function createRouterTestWrapper(
  Wrapper: (props: { children: ReactNode }) => ReactNode,
  { NavigationProvider }: Pick<TestNavigation, 'NavigationProvider'> = createTestNavigation(),
) {
  return ({ children }: { children: ReactNode }) => (
    <Wrapper>
      <NavigationProvider>{children}</NavigationProvider>
    </Wrapper>
  )
}

function hasRerender<Result>(
  rendered: Result,
): rendered is Result & { rerender: (ui: ReactElement) => void } {
  return typeof rendered === 'object' && rendered !== null && 'rerender' in rendered
}
