import type { LoaderFunctionArgs, RouteObject } from 'react-router'
import type { PageDataRoute } from './components/main-nav/route-prefetch'
import type { Locale } from '@/i18n/locale'
import type { Namespace } from '@/i18n/resources'
import { isEqual } from 'es-toolkit/predicate'
import { delay } from 'es-toolkit/promise'
import { isWorkspaceUnavailable, userProfileQueryOptions } from '@/features/account-profile/client'
import { APP_UNAVAILABLE_PATH } from '@/features/app-access-error/document-constants'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getRootI18n } from '@/i18n/instance'
import { normalizeLocale } from '@/i18n/locale'
import { loadLocaleBundle } from '@/i18n/locale-bundle'
import { reportClientError } from '@/service/client-error'
import { consoleQuery } from '@/service/console'
import { retryUnlessRefused } from '@/service/prefetch-query'
import { getQueryClient } from './get-query-client'

type RouteLoader = Pick<RouteObject, 'loader' | 'shouldRevalidate'>

const MAX_WAIT_MS = 1000
/** The startup screen stays for a request that is a little late, instead of giving way to a skeleton. */
const MAX_STARTUP_WAIT_MS = 3000

/** The condition `index.html` shows its startup screen on. */
const isStartingUp = () => document.querySelector('#root:empty, [data-app-loading]') !== null

/** Runs next to the page code when the route is entered, and not again while it stays matched. */
const loadOnce = (loader: (request: Request) => Promise<unknown>): RouteLoader => ({
  loader: async ({ request }) => {
    await loader(request)
    return null
  },
  shouldRevalidate: () => false,
})

/**
 * Waits for a request the first render needs. React keeps a Suspense fallback on screen for at least
 * 300 ms, so showing one for a short request costs more time than the request itself. When the
 * request is slow or fails, components show their own loading, error and retry states.
 */
const settleSoon = (request: Promise<unknown>) =>
  Promise.race([
    Promise.allSettled([request]),
    delay(isStartingUp() ? MAX_STARTUP_WAIT_MS : MAX_WAIT_MS),
  ])

/** Loads every translation, so a page never hides itself for a late one. */
async function loadTranslations() {
  const i18n = getRootI18n()
  try {
    await loadLocaleBundle(i18n, normalizeLocale(i18n.language))
  } catch (error) {
    // Components still load their own namespaces on demand.
    reportClientError(error)
  }
}

const loadProfile = () =>
  getQueryClient().query({ ...userProfileQueryOptions(), staleTime: 'static' })

const loadAccount = () => Promise.all([loadTranslations(), settleSoon(loadProfile())])

const canPreloadWorkspace = () =>
  loadProfile().then(
    ({ profile }) => !isWorkspaceUnavailable(profile),
    () => false,
  )

export const systemFeaturesLoader = loadOnce(async (request) => {
  const isErrorDocument =
    document.documentElement.dataset.appUnavailable === '1' ||
    new URL(request.url).pathname.endsWith(APP_UNAVAILABLE_PATH)
  if (isErrorDocument) return
  await settleSoon(
    getQueryClient().query({
      ...systemFeaturesQueryOptions(),
      staleTime: 'static',
      // `query` does not retry by default, which would report a brief outage as an error.
      retry: 3,
    }),
  )
})

export const translationsLoader = loadOnce(loadTranslations)

/** For routes that need a signed-in account and every translation. */
export const accountLoader = loadOnce(loadAccount)

/**
 * For the console, whose navigation and pages lay out differently depending on what the account may
 * do, its role in the workspace and the features that are on. Loading these here keeps links and
 * actions from appearing late and moving the page.
 */
export const consoleLoader = loadOnce(() => {
  const queryClient = getQueryClient()
  const options = { staleTime: 'static', retry: retryUnlessRefused } as const
  const { current } = consoleQuery.workspaces
  const loadWorkspace = async () => {
    if (!(await canPreloadWorkspace())) return
    await Promise.allSettled([
      queryClient.query({ ...current.rbac.myPermissions.get.queryOptions(), ...options }),
      queryClient.query({ ...current.summary.get.queryOptions(), ...options }),
      queryClient.query({ ...consoleQuery.features.get.queryOptions(), ...options }),
    ])
  }
  return Promise.all([loadTranslations(), settleSoon(loadWorkspace())])
})

/**
 * Requests a page's own data next to that of `consoleLoader`, instead of after the first render. The
 * page reads the same queries, and shows its own loading and error states.
 *
 * With `wait`, for a page that reads its main content with Suspense, the page usually opens
 * complete. It then accepts cached content at any age, because the page refreshes it after it
 * opens, and following the link to the open page again retries content that failed to load.
 */
export const pageDataLoader = (route: PageDataRoute, { wait = false } = {}): RouteLoader => {
  const requestData = async ({ request, params }: LoaderFunctionArgs) => {
    // Part of the navigation's chunk. A static import would add every list's code to the entry.
    const [{ requestPageQueries }, canPreload] = await Promise.all([
      import('./components/main-nav/route-prefetch'),
      canPreloadWorkspace(),
    ])
    if (!canPreload) return
    await requestPageQueries(
      getQueryClient(),
      route,
      {
        params,
        searchParams: new URL(request.url).searchParams,
        locale: getRootI18n().language as Locale,
      },
      wait ? { staleTime: 'static' } : undefined,
    )
  }

  return {
    loader: async (args) => {
      const loading = requestData(args).catch(reportClientError)
      if (wait) await settleSoon(loading)
      return null
    },
    // Another app, agent or dataset is another page. New filters are up to the page.
    ...(!wait && {
      shouldRevalidate: ({ currentParams, nextParams }) => !isEqual(currentParams, nextParams),
    }),
  }
}

/** For routes that need only a few namespaces, not every translation. */
export const namespacesLoader = (...namespaces: Namespace[]) =>
  loadOnce(() => settleSoon(getRootI18n().loadNamespaces(namespaces)))
