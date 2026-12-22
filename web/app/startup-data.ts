import type { RouteObject } from 'react-router'
import type { Namespace } from '@/i18n/resources'
import { delay } from 'es-toolkit/promise'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { APP_UNAVAILABLE_PATH } from '@/features/app-access-error/document-constants'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getRootI18n } from '@/i18n/instance'
import { normalizeLocale } from '@/i18n/locale'
import { loadLocaleBundle } from '@/i18n/locale-bundle'
import { reportClientError } from '@/service/client-error'
import { consoleQuery } from '@/service/console'
import { isUnauthorizedError } from '@/service/http-error'
import { getQueryClient } from './get-query-client'

type RouteLoader = Pick<RouteObject, 'loader' | 'shouldRevalidate'>

const MAX_WAIT_MS = 1000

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
  Promise.race([Promise.allSettled([request]), delay(MAX_WAIT_MS)])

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

const loadAccount = () =>
  Promise.all([
    loadTranslations(),
    settleSoon(getQueryClient().query({ ...userProfileQueryOptions(), staleTime: 'static' })),
  ])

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
 * For the console, whose pages lay out differently depending on what the account may do. Loading the
 * permissions here keeps actions from appearing late and moving the page.
 */
export const consoleLoader = loadOnce(() =>
  Promise.all([
    loadAccount(),
    settleSoon(
      getQueryClient().query({
        ...consoleQuery.workspaces.current.rbac.myPermissions.get.queryOptions(),
        staleTime: 'static',
        retry: (failureCount, error) => !isUnauthorizedError(error) && failureCount < 3,
      }),
    ),
  ]),
)

/** For routes that need only a few namespaces, not every translation. */
export const namespacesLoader = (...namespaces: Namespace[]) =>
  loadOnce(() => settleSoon(getRootI18n().loadNamespaces(namespaces)))
