import type { ComponentType, ReactNode } from 'react'
import type { RouteHandle } from '@/next/navigation'
import { Suspense, use, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, Outlet, useLocation, useMatches, useNavigate, useRouteError } from 'react-router'
import {
  isNotFoundError,
  isRedirectError,
  useParams,
  useRouter,
  useRouterRefreshRevision,
  useSearchParams,
} from '@/next/navigation'
import ConsoleError from './(console)/error'
import ConsoleLayout from './(console)/layout'
import ConsoleNotFound from './(console)/not-found'
import { LoadingPlaceholder } from './components/base/loading-placeholder'
import { I18nServerProvider } from './components/provider/i18n-server'
import AppError from './error'
import { getQueryClient } from './get-query-client'
import { TanStackQueryProvider } from './query-provider'

export type RouteEntryComponent =
  | ComponentType<Record<string, unknown>>
  | ((props: Record<string, unknown>) => Promise<ReactNode | void>)

function isAsyncFunction(
  fn: unknown,
): fn is (props: Record<string, unknown>) => Promise<ReactNode | void> {
  return Object.prototype.toString.call(fn) === '[object AsyncFunction]'
}

function searchParamsToObject(
  searchParams: URLSearchParams,
): Record<string, string | string[] | undefined> {
  const record: Record<string, string | string[] | undefined> = {}
  for (const key of new Set(searchParams.keys())) {
    const values = searchParams.getAll(key)
    record[key] = values.length > 1 ? values : values[0]
  }
  return record
}

function AsyncPromiseRenderer({ promise }: { promise: Promise<ReactNode | void> }) {
  const content = use(promise)
  return <>{content ?? null}</>
}

export function RoutePageAdapter({ component }: { component: RouteEntryComponent }) {
  const params = useParams()
  const searchParams = useSearchParams()
  const { i18n } = useTranslation([])
  const activeLanguage = i18n.language
  const refreshRevision = useRouterRefreshRevision()
  const searchObject = useMemo(() => searchParamsToObject(searchParams), [searchParams])
  const paramsKey = useMemo(
    () =>
      JSON.stringify(Object.entries(params).sort(([left], [right]) => left.localeCompare(right))),
    [params],
  )
  const paramsPromise = useMemo(() => Promise.resolve(params), [params])
  const searchParamsPromise = useMemo(() => Promise.resolve(searchObject), [searchObject])
  const routeProps = useMemo(
    () => ({ params: paramsPromise, searchParams: searchParamsPromise }),
    [paramsPromise, searchParamsPromise],
  )
  const asyncPromise = useMemo(() => {
    if (!isAsyncFunction(component)) return null
    return component({
      ...routeProps,
      __locale: activeLanguage,
      __refreshRevision: refreshRevision,
    })
  }, [activeLanguage, component, refreshRevision, routeProps])

  if (asyncPromise) {
    return (
      <Suspense
        key={paramsKey}
        fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}
      >
        <AsyncPromiseRenderer promise={asyncPromise} />
      </Suspense>
    )
  }

  const SyncComponent = component as ComponentType<Record<string, unknown>>
  return <SyncComponent key={paramsKey} params={paramsPromise} searchParams={searchParamsPromise} />
}

export function RouteLayoutAdapter({ component }: { component: RouteEntryComponent }) {
  const params = useParams()
  const { i18n } = useTranslation([])
  const activeLanguage = i18n.language
  const refreshRevision = useRouterRefreshRevision()
  const paramsPromise = useMemo(() => Promise.resolve(params), [params])
  const outlet = useMemo(() => <Outlet />, [])
  const routeProps = useMemo(
    () => ({ params: paramsPromise, children: outlet }),
    [outlet, paramsPromise],
  )
  const asyncPromise = useMemo(() => {
    if (!isAsyncFunction(component)) return null
    return component({
      ...routeProps,
      __locale: activeLanguage,
      __refreshRevision: refreshRevision,
    })
  }, [activeLanguage, component, refreshRevision, routeProps])

  if (asyncPromise) {
    return (
      <Suspense fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}>
        <AsyncPromiseRenderer promise={asyncPromise} />
      </Suspense>
    )
  }

  const SyncLayout = component as ComponentType<Record<string, unknown>>
  return <SyncLayout params={paramsPromise}>{outlet}</SyncLayout>
}

function normalizeRouteError(error: unknown): Error {
  if (error instanceof Error) return error
  return new Error(typeof error === 'string' ? error : 'Unexpected route error')
}

function normalizeRedirectDestination(href: string): string {
  if (!href.startsWith('/')) return href
  const suffixIndex = href.search(/[?#]/)
  const rawPathname = (suffixIndex === -1 ? href : href.slice(0, suffixIndex)) || '/'
  const suffix = suffixIndex === -1 ? '' : href.slice(suffixIndex)
  const canonicalPathname =
    rawPathname.length > 1 ? rawPathname.replace(/\/+$/, '') || '/' : rawPathname
  return `${canonicalPathname}${suffix}`
}

export function CanonicalPathGuard() {
  const location = useLocation()
  if (location.pathname.length > 1 && location.pathname.endsWith('/')) {
    const canonicalPathname = location.pathname.replace(/\/+$/, '') || '/'
    return (
      <Navigate
        to={{ pathname: canonicalPathname, search: location.search, hash: location.hash }}
        replace
      />
    )
  }
  return <Outlet />
}

export function RootHydrateFallback() {
  return <div className="min-h-dvh flex-1 bg-background-body" />
}

export function ExploreAppsRedirect() {
  const location = useLocation()
  return <Navigate to={{ pathname: '/', search: location.search, hash: location.hash }} replace />
}

function useRouteErrorRetry({ resetGlobalQueries = false }: { resetGlobalQueries?: boolean } = {}) {
  const location = useLocation()
  const navigate = useNavigate()
  const router = useRouter()

  return () => {
    if (resetGlobalQueries) {
      void getQueryClient().resetQueries({
        predicate: (query) => query.state.status === 'error',
      })
    }
    router.refresh()
    void navigate(`${location.pathname}${location.search}${location.hash}`, {
      replace: true,
      state: location.state,
    })
  }
}

export function AppRouteErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry()

  if (isRedirectError(error)) {
    return <Navigate to={normalizeRedirectDestination(error.destination)} replace />
  }
  if (isNotFoundError(error)) {
    return <ConsoleNotFound />
  }

  return <AppError error={normalizeRouteError(error)} retry={handleRetry} />
}

export function RootErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry({ resetGlobalQueries: true })

  if (isRedirectError(error)) {
    return <Navigate to={normalizeRedirectDestination(error.destination)} replace />
  }
  if (isNotFoundError(error)) {
    return <ConsoleNotFound />
  }

  return (
    <TanStackQueryProvider>
      <I18nServerProvider>
        <Suspense fallback={<RootHydrateFallback />}>
          <AppError error={normalizeRouteError(error)} retry={handleRetry} />
        </Suspense>
      </I18nServerProvider>
    </TanStackQueryProvider>
  )
}

export function ConsoleErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry()

  if (isRedirectError(error)) {
    return <Navigate to={normalizeRedirectDestination(error.destination)} replace />
  }
  if (isNotFoundError(error)) {
    return <ConsoleNotFound />
  }

  return <ConsoleError error={normalizeRouteError(error)} retry={handleRetry} />
}

export function ConsoleRouteShell() {
  const matches = useMatches()
  let DetailSidebarComponent: ComponentType | undefined
  for (let idx = matches.length - 1; idx >= 0; idx -= 1) {
    const candidate = (matches[idx]?.handle as RouteHandle | undefined)?.detailSidebar
    if (candidate) {
      DetailSidebarComponent = candidate
      break
    }
  }

  return (
    <ConsoleLayout detailSidebar={DetailSidebarComponent ? <DetailSidebarComponent /> : null}>
      <Suspense fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}>
        <Outlet />
      </Suspense>
    </ConsoleLayout>
  )
}
