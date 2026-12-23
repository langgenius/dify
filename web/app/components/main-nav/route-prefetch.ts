import type { ConsoleSystemFeatureResponse } from '@dify/contracts/api/console/system-features/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { Params } from 'react-router'
import type { Locale } from '@/i18n/locale'
import type { PrefetchPolicy, PrefetchQuery } from '@/service/prefetch-query'
import { noop } from '@tanstack/react-query'
import { matchRoutes } from 'react-router'
import { getStudioRouteQueries } from '@/app/components/apps/queries'
import { parseDocumentListRouteQuery } from '@/app/components/datasets/documents/route-query'
import {
  datasetListInfiniteOptions,
  knowledgeViewParser,
  parseDatasetsRouteQuery,
} from '@/app/components/datasets/list/queries'
import { learnDifyQueryOptions } from '@/app/components/explore/learn-dify/queries'
import { isLearnDifyHidden } from '@/app/components/explore/learn-dify/storage'
import {
  parsePublishedAppsUrlQuery,
  publishedAppsInfiniteOptions,
} from '@/app/components/explore/published-apps/queries'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { getRosterRouteQueries } from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { parseSkillsRouteQuery, skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { prefetchQuery, retryUnlessRefused } from '@/service/prefetch-query'

type PageContext = { params: Params; searchParams: URLSearchParams; locale: Locale }

const isModelProvider = ({ params }: PageContext) => params['*'] === 'model-provider'

/** What each page shows first. A layout and the page inside it have an entry each. */
const PAGE_QUERIES = {
  '/': ({ locale }) => [homeExploreAppsQueryOptions(locale), homeRecentAppsQueryOptions()],
  '/apps': ({ searchParams }) => getStudioRouteQueries(searchParams),
  // The workflow draft is left to the editor: the previous page may still be saving it.
  '/app/:appId': ({ params: { appId = '' } }) => [
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  ],
  '/app/:appId/configuration': () => [consoleQuery.files.upload.get.queryOptions()],
  '/agents': ({ searchParams }) => getRosterRouteQueries(searchParams),
  '/agents/:agentId': ({ params: { agentId = '' } }) =>
    isAgentV2Enabled()
      ? [
          consoleQuery.agent.byAgentId.get.queryOptions({
            input: { params: { agent_id: agentId } },
          }),
        ]
      : [],
  '/datasets': ({ searchParams }) =>
    // The other view has a list of its own.
    knowledgeViewParser.parse(searchParams.get('view') ?? '') === 'agent'
      ? []
      : [datasetListInfiniteOptions(parseDatasetsRouteQuery(searchParams))],
  '/datasets/:datasetId': ({ params: { datasetId = '' } }) => [
    consoleQuery.datasets.byDatasetId.get.queryOptions({
      input: { params: { dataset_id: datasetId } },
    }),
  ],
  '/datasets/:datasetId/documents': ({ params: { datasetId = '' }, searchParams }) => [
    consoleQuery.datasets.byDatasetId.documents.get.queryOptions({
      input: {
        params: { dataset_id: datasetId },
        query: parseDocumentListRouteQuery(searchParams),
      },
    }),
  ],
  '/integrations/*': (context) =>
    isModelProvider(context)
      ? [consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions()]
      : [],
  '/published-apps': ({ searchParams }) => {
    const { category, sort_by: sortBy } = parsePublishedAppsUrlQuery(searchParams)
    return [publishedAppsInfiniteOptions({ category, sortBy })]
  },
  '/skills': ({ searchParams }) => [skillsListInfiniteOptions(parseSkillsRouteQuery(searchParams))],
} satisfies Record<string, (context: PageContext) => PrefetchQuery[]>

export type PageDataRoute = keyof typeof PAGE_QUERIES

/** What a page also shows first when a system feature is on. */
const FEATURE_QUERIES: Partial<
  Record<
    PageDataRoute,
    (systemFeatures: ConsoleSystemFeatureResponse, context: PageContext) => PrefetchQuery[]
  >
> = {
  '/': ({ enable_explore_banner, enable_learn_app }, { locale }) => [
    ...(enable_explore_banner ? [homeExploreBannersQueryOptions(locale)] : []),
    ...(enable_learn_app && !isLearnDifyHidden() ? [learnDifyQueryOptions(locale)] : []),
  ],
  '/integrations/*': ({ deployment_edition }, context) =>
    deployment_edition === 'CLOUD' && isModelProvider(context)
      ? [
          consoleQuery.trialModels.get.queryOptions(),
          consoleQuery.workspaces.current.modelProviders.credits.get.queryOptions(),
        ]
      : [],
}

const pageRoutes = Object.keys(PAGE_QUERIES).map((path) => ({ path: path as PageDataRoute }))

/**
 * The queries of the page behind a main navigation link. Empty for a link to anything else. A page
 * inside a layout with its own entry would need the queries of both.
 */
export function getLinkQueries(
  href: string,
  { queryClient, locale }: { queryClient: QueryClient; locale: Locale },
): PrefetchQuery[] {
  if (!href.startsWith('/') || href.startsWith('//')) return []
  const { pathname, searchParams } = new URL(href, 'http://localhost')
  const match = matchRoutes(pageRoutes, pathname)?.[0]
  if (!match) return []

  const { path } = match.route
  const context = { params: match.params, searchParams, locale }
  const systemFeatures = queryClient.getQueryData(systemFeaturesQueryOptions().queryKey)
  return [
    ...PAGE_QUERIES[path](context),
    ...((systemFeatures && FEATURE_QUERIES[path]?.(systemFeatures, context)) ?? []),
  ]
}

/**
 * Requests the queries of a page that is being opened, and settles when they do. The page's
 * components join these requests and show the errors, so failures stay silent here.
 */
export async function requestPageQueries(
  queryClient: QueryClient,
  route: PageDataRoute,
  context: PageContext,
  policy?: PrefetchPolicy,
) {
  const request = (queries: PrefetchQuery[]) =>
    Promise.all(
      queries.map((query) =>
        prefetchQuery(queryClient, query, {
          ...policy,
          meta: { ...query.meta, errorToast: false },
        }),
      ),
    )
  const requestFeatureQueries = async () => {
    const getFeatureQueries = FEATURE_QUERIES[route]
    if (!getFeatureQueries) return
    // On a first visit the system features are still loading at this point.
    const systemFeatures = await queryClient
      .query({ ...systemFeaturesQueryOptions(), staleTime: 'static', retry: retryUnlessRefused })
      .catch(noop)
    if (systemFeatures) await request(getFeatureQueries(systemFeatures, context))
  }

  await Promise.all([request(PAGE_QUERIES[route](context)), requestFeatureQueries()])
}
