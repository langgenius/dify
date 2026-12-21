import type { AppRouterInstance, NavigateOptions, RouteParams } from './navigation-context'
import { useContext, useMemo } from 'react'
import {
  useInRouterContext,
  useLocation,
  useMatches,
  useNavigate,
  useParams as useReactRouterParams,
  useRevalidator,
  useSearchParams as useReactRouterSearchParams,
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

function stripLeadingBasePath(href: string): string {
  const basePath = env.NEXT_PUBLIC_BASE_PATH
  if (!basePath || !href.startsWith('/')) return href
  if (href === basePath) return '/'
  if (href.startsWith(`${basePath}/`) || href.startsWith(`${basePath}?`) || href.startsWith(`${basePath}#`))
    return href.slice(basePath.length) || '/'
  return href
}

function isExternalHref(href: string): boolean {
  return /^[a-z][a-z\d+\-.]*:/i.test(href) || href.startsWith('//')
}

function createFallbackRouter(
  standaloneRouter: Partial<AppRouterInstance> | null,
): AppRouterInstance {
  const canNavigateDocument =
    typeof window !== 'undefined' && process.env.NODE_ENV !== 'test'

  return {
    push: (href, options) => {
      if (standaloneRouter?.push) {
        standaloneRouter.push(href, options)
        return
      }
      if (canNavigateDocument) window.location.assign(href)
    },
    replace: (href, options) => {
      if (standaloneRouter?.replace) {
        standaloneRouter.replace(href, options)
        return
      }
      if (canNavigateDocument) window.location.replace(href)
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
        void navigate(stripLeadingBasePath(href), {
          preventScrollReset: options?.scroll === false,
        })
      },
      replace: (href: string, options?: NavigateOptions) => {
        if (isExternalHref(href)) {
          window.location.replace(href)
          return
        }
        void navigate(stripLeadingBasePath(href), {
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
  if (testCtx) return testCtx.pathname
  if (!inRouter) return typeof window !== 'undefined' ? window.location.pathname : '/'
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useLocation().pathname
}

const emptySearchParams = new ReadonlyURLSearchParams()

export function useSearchParams(): ReadonlyURLSearchParams {
  const testCtx = useContext(TestNavigationContext)
  const inRouter = useInRouterContext()
  if (testCtx) return testCtx.searchParams
  if (!inRouter) {
    return typeof window !== 'undefined'
      ? new ReadonlyURLSearchParams(window.location.search)
      : emptySearchParams
  }
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const [searchParams] = useReactRouterSearchParams()
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useMemo(() => new ReadonlyURLSearchParams(searchParams), [searchParams])
}

export function useParams<T extends RouteParams = RouteParams>(): T {
  const testCtx = useContext(TestNavigationContext)
  const inRouter = useInRouterContext()
  if (testCtx) return testCtx.params as T
  if (!inRouter) return {} as T
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const rawParams = useReactRouterParams()
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useMemo(() => {
    const normalized: Record<string, string | string[] | undefined> = { ...rawParams }
    if (typeof rawParams['*'] === 'string') {
      const splat = rawParams['*'].split('/').filter(Boolean)
      normalized.slug ??= splat.length ? splat : undefined
      normalized.category ??= splat.length ? splat : undefined
    }
    return normalized as T
  }, [rawParams])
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
