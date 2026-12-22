import type { ConsoleSystemFeatureResponse } from '@dify/contracts/api/console/system-features/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { Params } from 'react-router'
import type { IntentInfinitePrefetcher, IntentPrefetcher } from '@/hooks/use-prefetch-on-intent'
import type { Locale } from '@/i18n/locale'
import { noop } from '@tanstack/react-query'
import { generatePath } from 'react-router'
import {
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
  parseAppsListUrlQuery,
} from '@/app/components/apps/queries'
import { parseDocumentListRouteQuery } from '@/app/components/datasets/documents/route-query'
import {
  datasetListInfiniteOptions,
  knowledgeViewParser,
  parseDatasetsRouteQuery,
} from '@/app/components/datasets/list/queries'
import {
  parsePublishedAppsUrlQuery,
  publishedAppsInfiniteOptions,
} from '@/app/components/explore/published-apps/queries'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import {
  difyRosterInfiniteOptions,
  isExternalRosterUrl,
  parseDifyRosterUrlQuery,
} from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { parseSkillsRouteQuery, skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

function parseInternalHref(
  href: string,
): { pathname: string; searchParams: URLSearchParams } | null {
  if (!href.startsWith('/') || href.startsWith('//')) return null

  try {
    const url = new URL(href, 'http://localhost')
    return { pathname: url.pathname, searchParams: url.searchParams }
  } catch {
    return null
  }
}

export function prefetchStaticRouteQueries({
  queryClient,
  href,
  currentPathname,
  locale,
  prefetch,
  prefetchInfinite,
}: {
  queryClient: QueryClient
  href: string
  currentPathname?: string
  locale: Locale
  prefetch: IntentPrefetcher
  prefetchInfinite: IntentInfinitePrefetcher
}): void {
  const parsed = parseInternalHref(href)
  if (!parsed) return
  if (currentPathname && parsed.pathname === currentPathname) return

  switch (parsed.pathname) {
    case '/': {
      prefetch(homeExploreAppsQueryOptions(locale))
      prefetch(homeRecentAppsQueryOptions())
      break
    }
    case '/apps': {
      const appListQuery = buildAppListQueryInput(parseAppsListUrlQuery(parsed.searchParams))
      prefetchInfinite(appsListInfiniteOptions(appListQuery))
      prefetch(appsStarredQueryOptions(appListQuery))
      break
    }
    case '/datasets': {
      // The other view has a list of its own.
      if (knowledgeViewParser.parse(parsed.searchParams.get('view') ?? '') === 'agent') return
      prefetchInfinite(datasetListInfiniteOptions(parseDatasetsRouteQuery(parsed.searchParams)))
      return
    }
    case '/agents': {
      if (isExternalRosterUrl(parsed.searchParams)) return
      prefetchInfinite(difyRosterInfiniteOptions(parseDifyRosterUrlQuery(parsed.searchParams)))
      return
    }
    case '/skills': {
      prefetchInfinite(skillsListInfiniteOptions(parseSkillsRouteQuery(parsed.searchParams)))
      return
    }
    case '/published-apps': {
      const { category, sort_by: sortBy } = parsePublishedAppsUrlQuery(parsed.searchParams)
      prefetchInfinite(publishedAppsInfiniteOptions({ category, sortBy }))
      break
    }
    case '/integrations/model-provider': {
      prefetch(consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions())
      break
    }
    default:
      break
  }

  const systemFeatures = queryClient.getQueryData(systemFeaturesQueryOptions().queryKey)
  if (systemFeatures)
    prefetchFeatureQueries({ pathname: parsed.pathname, systemFeatures, locale, prefetch })
}

/** Queries that a page sends only when a system feature is on. */
function prefetchFeatureQueries({
  pathname,
  systemFeatures,
  locale,
  prefetch,
}: {
  pathname: string
  systemFeatures: ConsoleSystemFeatureResponse
  locale: Locale
  prefetch: IntentPrefetcher
}) {
  if (pathname === '/' && systemFeatures.enable_explore_banner)
    prefetch(homeExploreBannersQueryOptions(locale))
  if (
    pathname === '/integrations/model-provider' &&
    systemFeatures.deployment_edition === 'CLOUD'
  ) {
    prefetch(consoleQuery.trialModels.get.queryOptions())
    prefetch(consoleQuery.workspaces.current.modelProviders.credits.get.queryOptions())
  }
}

/** Routes whose loader starts the page's queries. Each one starts only the queries it renders. */
export type PageDataRoute =
  | '/'
  | '/apps'
  | '/app/:appId'
  | '/app/:appId/configuration'
  | '/agents'
  | '/agents/:agentId'
  | '/datasets'
  | '/datasets/:datasetId'
  | '/datasets/:datasetId/documents'
  | '/integrations/*'
  | '/published-apps'
  | '/skills'

/**
 * Starts the queries of a page that is being opened, without waiting for them. The page's own
 * observers join these requests, so they retry like observers do, and failures stay silent here.
 * `retry` is for queries without a policy of their own.
 */
export async function startPageQueries({
  queryClient,
  route,
  params,
  searchParams,
  locale,
  retry,
}: {
  queryClient: QueryClient
  route: PageDataRoute
  params: Params
  searchParams: URLSearchParams
  locale: Locale
  retry: (failureCount: number, error: unknown) => boolean
}) {
  const prefetch: IntentPrefetcher = (options) =>
    void queryClient
      .query({
        ...options,
        retry: options.retry ?? retry,
        meta: { ...options.meta, errorToast: false },
      })
      .catch(noop)
  const prefetchInfinite: IntentInfinitePrefetcher = (options) =>
    void queryClient
      .infiniteQuery({
        ...options,
        retry: options.retry ?? retry,
        meta: { ...options.meta, errorToast: false },
      })
      .catch(noop)
  const { appId = '', agentId = '', datasetId = '' } = params

  switch (route) {
    // The workflow draft is left to the editor: the previous page may still be saving it.
    case '/app/:appId':
      prefetch(consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }))
      return
    case '/app/:appId/configuration':
      prefetch(consoleQuery.files.upload.get.queryOptions())
      return
    case '/agents/:agentId':
      if (!isAgentV2Enabled()) return
      prefetch(
        consoleQuery.agent.byAgentId.get.queryOptions({
          input: { params: { agent_id: agentId } },
        }),
      )
      return
    case '/datasets/:datasetId':
      prefetch(
        consoleQuery.datasets.byDatasetId.get.queryOptions({
          input: { params: { dataset_id: datasetId } },
        }),
      )
      return
    case '/datasets/:datasetId/documents':
      prefetch(
        consoleQuery.datasets.byDatasetId.documents.get.queryOptions({
          input: {
            params: { dataset_id: datasetId },
            query: parseDocumentListRouteQuery(searchParams),
          },
        }),
      )
      return
    case '/agents':
      if (!isAgentV2Enabled()) return
      break
    default:
      break
  }

  const pathname = generatePath(route, { '*': params['*'] ?? '' })
  const href = `${pathname}?${searchParams}`
  prefetchStaticRouteQueries({ queryClient, href, locale, prefetch, prefetchInfinite })

  // On a first visit the system features are still loading at this point.
  if (pathname !== '/' && pathname !== '/integrations/model-provider') return
  const systemFeatures = await queryClient
    .query({ ...systemFeaturesQueryOptions(), staleTime: 'static', retry })
    .catch(noop)
  if (systemFeatures) prefetchFeatureQueries({ pathname, systemFeatures, locale, prefetch })
}
