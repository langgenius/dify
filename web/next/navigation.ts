import type { AppRouterInstance, NavigateOptions, RouteParams } from './navigation-context'
import { useContext, useMemo } from 'react'
import {
  UNSAFE_DataRouterStateContext,
  useInRouterContext,
  useLocation,
  useNavigate,
  useParams as useReactRouterParams,
} from 'react-router'
import { env } from '@/env'
import {
  isExternalHref,
  normalizeInternalHref,
  normalizePathname,
  stripBasePath,
  withBasePath,
} from '@/utils/url-path'
import { ReadonlyURLSearchParams } from './navigation-context'

export type { AppRouterInstance }
export { ReadonlyURLSearchParams } from './navigation-context'

export type RouteHandle = {
  routeGroup?: string
  detailSidebar?: React.ComponentType
  metadataModule?: {
    metadata?: unknown
    generateMetadata?: (args: {
      params: Promise<Record<string, unknown>>
      searchParams: Promise<Record<string, string | string[] | undefined>>
    }) => unknown
  }
}

function navigateDocument(method: 'assign' | 'replace', href: string) {
  if (process.env.NODE_ENV === 'test') return
  window.location[method](
    isExternalHref(href)
      ? href
      : withBasePath(normalizeInternalHref(href), env.NEXT_PUBLIC_BASE_PATH),
  )
}

/** Loads whole documents, for components that render outside the router. */
const documentRouter: AppRouterInstance = {
  push: (href) => navigateDocument('assign', href),
  replace: (href) => navigateDocument('replace', href),
  back: () => window.history.back(),
  forward: () => window.history.forward(),
  prefetch: () => {},
}

function useActiveRouterHooks(): AppRouterInstance {
  const navigate = useNavigate()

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
      prefetch: () => {},
    }),
    [navigate],
  )
}

export function useRouter(): AppRouterInstance {
  const inRouter = useInRouterContext()
  if (!inRouter) return documentRouter
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useActiveRouterHooks()
}

export function usePathname(): string {
  const inRouter = useInRouterContext()
  if (!inRouter) {
    return typeof window !== 'undefined'
      ? normalizePathname(stripBasePath(window.location.pathname, env.NEXT_PUBLIC_BASE_PATH))
      : '/'
  }
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return normalizePathname(useLocation().pathname)
}

const emptySearchParams = new ReadonlyURLSearchParams()

/**
 * The query of the last router navigation. It leaves out shallow nuqs updates, so read a param that
 * nuqs writes with `useQueryState`, or the whole query with nuqs' `useOptimisticSearchParams`.
 */
export function useSearchParams(): ReadonlyURLSearchParams {
  const inRouter = useInRouterContext()
  if (!inRouter) {
    return typeof window !== 'undefined'
      ? new ReadonlyURLSearchParams(window.location.search)
      : emptySearchParams
  }
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const { search } = useLocation()

  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  return useMemo(() => new ReadonlyURLSearchParams(search), [search])
}

const emptyParams: RouteParams = {}

export function useParams<T extends RouteParams = RouteParams>(): T {
  const inRouter = useInRouterContext()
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
  const dataRouterState = useContext(UNSAFE_DataRouterStateContext)
  const inRouter = useInRouterContext()
  if (!inRouter) return []
  // eslint-disable-next-line react-hooks/rules-of-hooks -- Router presence is invariant for a mounted component tree.
  const location = useLocation()
  const pathSegments = location.pathname.split('/').filter(Boolean)
  const groupMatch = dataRouterState?.matches.find(
    (match) => (match.route.handle as RouteHandle | undefined)?.routeGroup !== undefined,
  )
  const routeGroup = (groupMatch?.route.handle as RouteHandle | undefined)?.routeGroup
  return routeGroup ? [routeGroup, ...pathSegments] : pathSegments
}

export function useSelectedLayoutSegment(): string | null {
  const segments = useSelectedLayoutSegments()
  // For nested detail layouts like `/app/:appId/logs` or `/datasets/:datasetId/documents`,
  // the leaf layout segment below `[appId]` / `[datasetId]` is at index 2 (or 3 when routeGroup is prepended).
  const withoutGroup = segments[0]?.startsWith('(') ? segments.slice(1) : segments
  if (withoutGroup.length >= 3 && ['app', 'datasets', 'agents', 'snippets', 'external-agent'].includes(withoutGroup[0]!)) {
    return withoutGroup[2] ?? null
  }
  return withoutGroup[0] ?? null
}
