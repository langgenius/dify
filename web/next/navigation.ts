import type { AppRouterInstance, NavigateOptions, RouteParams } from './navigation-context'
import { useContext, useMemo, useSyncExternalStore } from 'react'
import {
  useInRouterContext,
  useLocation,
  useMatches,
  useNavigate,
  useParams as useReactRouterParams,
  useRevalidator,
} from 'react-router'
import { env } from '@/env'
import {
  NotFoundError,
  ReadonlyURLSearchParams,
  RedirectError,
  StandaloneRouterContext,
  TestNavigationContext,
} from './navigation-context'

export type { AppRouterInstance }
export { isNotFoundError, isRedirectError, ReadonlyURLSearchParams } from './navigation-context'

export type RouteHandle = {
  routeGroup?: string
  segments?: string[]
  detailSidebar?: React.ComponentType
  metadataModule?: {
    metadata?: unknown
    generateMetadata?: (args: {
      params: Promise<Record<string, unknown>>
      searchParams: Promise<Record<string, string | string[] | undefined>>
    }) => unknown
  }
}

function stripLeadingBasePath(pathname: string): string {
  const basePath = env.NEXT_PUBLIC_BASE_PATH
  if (!basePath || !pathname.startsWith('/')) return pathname
  if (pathname === basePath) return '/'
  if (
    pathname.startsWith(`${basePath}/`) ||
    pathname.startsWith(`${basePath}?`) ||
    pathname.startsWith(`${basePath}#`)
  )
    return pathname.slice(basePath.length) || '/'
  return pathname
}

function normalizePathname(pathname: string): string {
  return pathname.length > 1 ? pathname.replace(/\/+$/, '') || '/' : pathname
}

function normalizeInternalHref(href: string): string {
  if (!href.startsWith('/')) return href
  const suffixIndex = href.search(/[?#]/)
  const rawPathname = (suffixIndex === -1 ? href : href.slice(0, suffixIndex)) || '/'
  const suffix = suffixIndex === -1 ? '' : href.slice(suffixIndex)
  return `${normalizePathname(rawPathname)}${suffix}`
}

function withBasePath(href: string): string {
  const basePath = env.NEXT_PUBLIC_BASE_PATH
  if (!basePath || !href.startsWith('/')) return href
  if (href === '/') return basePath
  return `${basePath}${href}`
}

function isExternalHref(href: string): boolean {
  return /^[a-z][a-z\d+\-.]*:/i.test(href) || href.startsWith('//')
}

let historyRevision = 0
let refreshRevision = 0
let syncedRouterKey: string | null = null
let syncedRouterRevision = 0
const patchedHistories = new WeakSet<History>()
const historyListeners = new Set<() => void>()
const refreshListeners = new Set<() => void>()

function getReactRouterStateKey(state: unknown): string | null {
  if (
    typeof state === 'object' &&
    state !== null &&
    'key' in state &&
    typeof state.key === 'string' &&
    'idx' in state &&
    typeof state.idx === 'number'
  ) {
    return state.key
  }
  return null
}

function notifyHistoryListeners() {
  historyRevision += 1
  for (const listener of historyListeners) listener()
}

function notifyRefreshListeners() {
  refreshRevision += 1
  for (const listener of refreshListeners) listener()
}

function subscribeRefresh(listener: () => void): () => void {
  refreshListeners.add(listener)
  return () => {
    refreshListeners.delete(listener)
  }
}

function getRefreshRevision(): number {
  return refreshRevision
}

export function useRouterRefreshRevision(): number {
  return useSyncExternalStore(subscribeRefresh, getRefreshRevision, getServerHistoryRevision)
}

function ensureHistoryPatched() {
  if (typeof window === 'undefined' || patchedHistories.has(window.history)) return
  patchedHistories.add(window.history)

  const originalPushState = window.history.pushState
  const originalReplaceState = window.history.replaceState

  window.history.pushState = function (...args) {
    const previousKey = getReactRouterStateKey(window.history.state)
    const nextKey = getReactRouterStateKey(args[0])
    originalPushState.apply(this, args)
    // Skip React Router's own route transitions (which assign a fresh router state `key`
    // before a suspended destination route commits) so outgoing routes keep their own location.
    if (nextKey !== null && nextKey !== previousKey) return
    notifyHistoryListeners()
  }

  window.history.replaceState = function (...args) {
    const previousKey = getReactRouterStateKey(window.history.state)
    const nextKey = getReactRouterStateKey(args[0])
    originalReplaceState.apply(this, args)
    if (nextKey !== null && nextKey !== previousKey) return
    notifyHistoryListeners()
  }

  window.addEventListener('popstate', notifyHistoryListeners)
}

function subscribeHistory(listener: () => void): () => void {
  ensureHistoryPatched()
  historyListeners.add(listener)
  return () => {
    historyListeners.delete(listener)
  }
}

function getHistoryRevision(): number {
  ensureHistoryPatched()
  return historyRevision
}

function getServerHistoryRevision(): number {
  return 0
}

function resolveRouterWithHistoryLocation(
  routerLocation: { key: string; pathname: string; search: string },
  revision: number,
): { pathname: string; search: string } {
  if (syncedRouterKey !== routerLocation.key) {
    syncedRouterKey = routerLocation.key
    syncedRouterRevision = revision
  }

  if (typeof window !== 'undefined' && revision !== syncedRouterRevision) {
    return {
      pathname: stripLeadingBasePath(window.location.pathname),
      search: window.location.search,
    }
  }

  return {
    pathname: routerLocation.pathname,
    search: routerLocation.search,
  }
}

function createFallbackRouter(
  standaloneRouter: Partial<AppRouterInstance> | null,
): AppRouterInstance {
  const canNavigateDocument =
    typeof window !== 'undefined' && process.env.NODE_ENV !== 'test'

  return {
    push: (href, options) => {
      const normalized = isExternalHref(href) ? href : normalizeInternalHref(href)
      if (standaloneRouter?.push) {
        standaloneRouter.push(normalized, options)
        return
      }
      if (canNavigateDocument) {
        window.location.assign(isExternalHref(normalized) ? normalized : withBasePath(normalized))
      }
    },
    replace: (href, options) => {
      const normalized = isExternalHref(href) ? href : normalizeInternalHref(href)
      if (standaloneRouter?.replace) {
        standaloneRouter.replace(normalized, options)
        return
      }
      if (canNavigateDocument) {
        window.location.replace(isExternalHref(normalized) ? normalized : withBasePath(normalized))
      }
    },
    back: () => {
      if (standaloneRouter?.back) {
        standaloneRouter.back()
        return
      }
      if (typeof window !== 'undefined') window.history.back()
    },
    forward: () => {
      if (standaloneRouter?.forward) {
        standaloneRouter.forward()
        return
      }
      if (typeof window !== 'undefined') window.history.forward()
    },
    refresh: () => {
      if (standaloneRouter?.refresh) {
        standaloneRouter.refresh()
        return
      }
      if (canNavigateDocument) window.location.reload()
    },
    prefetch: (href) => {
      standaloneRouter?.prefetch?.(href)
    },
  }
}

function useActiveRouterHooks(): AppRouterInstance {
  const navigate = useNavigate()
  const revalidator = useRevalidator()

  return useMemo<AppRouterInstance>(
    () => ({
      push: (href: string, options?: NavigateOptions) => {
        if (isExternalHref(href)) {
          window.location.assign(href)
          return
        }
        void navigate(normalizeInternalHref(href), {
          preventScrollReset: options?.scroll === false,
        })
      },
      replace: (href: string, options?: NavigateOptions) => {
        if (isExternalHref(href)) {
          window.location.replace(href)
          return
        }
        void navigate(normalizeInternalHref(href), {
          replace: true,
          preventScrollReset: options?.scroll === false,
        })
      },
      back: () => {
        void navigate(-1)
      },
      forward: () => {
        void navigate(1)
      },
      refresh: () => {
        notifyRefreshListeners()
        void revalidator.revalidate()
      },
      prefetch: () => {},
    }),
    [navigate, revalidator],
  )
}

export function useRouter(): AppRouterInstance {
  const testCtx = useContext(TestNavigationContext)
  const standaloneRouter = useContext(StandaloneRouterContext)
  const inRouter = useInRouterContext()
  const fallbackRouter = useMemo(
    () => createFallbackRouter(standaloneRouter),
    [standaloneRouter],
  )
  if (testCtx) return testCtx.router
  if (!inRouter) return fallbackRouter
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useActiveRouterHooks()
}

export function usePathname(): string {
  const testCtx = useContext(TestNavigationContext)
  const inRouter = useInRouterContext()
  const revision = useSyncExternalStore(
    subscribeHistory,
    getHistoryRevision,
    getServerHistoryRevision,
  )
  if (testCtx) return testCtx.pathname
  if (!inRouter) {
    return typeof window !== 'undefined'
      ? normalizePathname(stripLeadingBasePath(window.location.pathname))
      : '/'
  }
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const routerLocation = useLocation()
  return normalizePathname(resolveRouterWithHistoryLocation(routerLocation, revision).pathname)
}

const emptySearchParams = new ReadonlyURLSearchParams()

export function useSearchParams(): ReadonlyURLSearchParams {
  const testCtx = useContext(TestNavigationContext)
  const inRouter = useInRouterContext()
  const revision = useSyncExternalStore(
    subscribeHistory,
    getHistoryRevision,
    getServerHistoryRevision,
  )
  if (testCtx) return testCtx.searchParams
  if (!inRouter) {
    return typeof window !== 'undefined'
      ? new ReadonlyURLSearchParams(window.location.search)
      : emptySearchParams
  }
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const routerLocation = useLocation()
  const effectiveSearch = resolveRouterWithHistoryLocation(routerLocation, revision).search

  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useMemo(() => new ReadonlyURLSearchParams(effectiveSearch), [effectiveSearch])
}

const emptyParams: RouteParams = {}

export function useParams<T extends RouteParams = RouteParams>(): T {
  const testCtx = useContext(TestNavigationContext)
  const inRouter = useInRouterContext()
  if (testCtx) return testCtx.params as T
  if (!inRouter) return emptyParams as T
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const rawParams = useReactRouterParams()
  const serializedParams = JSON.stringify(rawParams)
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useMemo(() => {
    const parsed = JSON.parse(serializedParams) as Record<string, string | undefined>
    const normalized: Record<string, string | string[] | undefined> = { ...parsed }
    if (typeof parsed['*'] === 'string') {
      const splat = parsed['*'].split('/').filter(Boolean)
      normalized.slug ??= splat.length ? splat : undefined
      normalized.category ??= splat.length ? splat : undefined
    }
    return normalized as T
  }, [serializedParams])
}

export function useSelectedLayoutSegments(): string[] {
  const testCtx = useContext(TestNavigationContext)
  const inRouter = useInRouterContext()
  if (testCtx) return testCtx.segments
  if (!inRouter) return []
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const location = useLocation()
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  let matches: ReturnType<typeof useMatches> = []
  try {
    // eslint-disable-next-line react-hooks/rules-of-hooks -- Only Data Routers support useMatches; MemoryRouter falls back to pathname segments.
    matches = useMatches()
  } catch {
    matches = []
  }

  const pathSegments = location.pathname.split('/').filter(Boolean)
  const groupMatch = matches.find(
    (match) => (match.handle as RouteHandle | undefined)?.routeGroup !== undefined,
  )
  const routeGroup = (groupMatch?.handle as RouteHandle | undefined)?.routeGroup
  return routeGroup ? [routeGroup, ...pathSegments] : pathSegments
}

export function useSelectedLayoutSegment(): string | null {
  const testCtx = useContext(TestNavigationContext)
  if (testCtx) return testCtx.segments[0] ?? null
  // eslint-disable-next-line react-hooks/rules-of-hooks -- TestNavigationContext branch above is invariant per tree.
  const segments = useSelectedLayoutSegments()
  // For nested detail layouts like `/app/:appId/logs` or `/datasets/:datasetId/documents`,
  // the leaf layout segment below `[appId]` / `[datasetId]` is at index 2 (or 3 when routeGroup is prepended).
  const withoutGroup = segments[0]?.startsWith('(') ? segments.slice(1) : segments
  if (withoutGroup.length >= 3 && ['app', 'datasets', 'agents', 'snippets', 'external-agent'].includes(withoutGroup[0]!)) {
    return withoutGroup[2] ?? null
  }
  return withoutGroup[0] ?? null
}

export function redirect(url: string): never {
  throw new RedirectError(url)
}

export function notFound(): never {
  throw new NotFoundError()
}
