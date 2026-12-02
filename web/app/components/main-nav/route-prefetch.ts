import type { QueryClient } from '@tanstack/react-query'
import type { Locale } from '@/i18n'
import { prefetchAppsRouteQueries } from '@/app/components/apps/queries'
import { prefetchDatasetsRouteQueries } from '@/app/components/datasets/list/queries'
import { prefetchPublishedAppsRouteQueries } from '@/app/components/explore/published-apps/queries'
import { prefetchAgentsRouteQueries } from '@/features/agent-v2/roster/queries'
import { prefetchHomeRouteQueries } from '@/features/home/queries'
import { prefetchSkillsRouteQueries } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

// Static routes whose `page.tsx` is a synchronous shell with zero server-side API calls,
// so full Next.js `<Link prefetch={true}>` caches only the tiny Flight shell and JS chunk.
const SYNC_SHELL_STATIC_ROUTE_PATHNAMES = new Set([
  '/apps',
  '/datasets',
  '/agents',
  '/skills',
  '/published-apps',
  '/snippets',
  '/marketplace',
  '/contacts',
])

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

export function shouldPrefetchFullStaticRoute(href: string): boolean {
  const parsed = parseInternalHref(href)
  if (!parsed) return false
  return SYNC_SHELL_STATIC_ROUTE_PATHNAMES.has(parsed.pathname)
}

export function prefetchStaticRouteQueries(
  queryClient: QueryClient,
  href: string,
  {
    currentPathname,
    locale,
  }: {
    currentPathname?: string
    locale: Locale
  },
): void {
  const parsed = parseInternalHref(href)
  if (!parsed) return
  if (currentPathname && parsed.pathname === currentPathname) return

  switch (parsed.pathname) {
    case '/': {
      const enableExploreBanner =
        queryClient.getQueryData(systemFeaturesQueryOptions().queryKey)?.enable_explore_banner ??
        false
      prefetchHomeRouteQueries(queryClient, { locale, enableExploreBanner })
      return
    }
    case '/apps': {
      prefetchAppsRouteQueries(queryClient, parsed.searchParams)
      return
    }
    case '/datasets': {
      const enableKnowledgeFs =
        queryClient.getQueryData(consoleQuery.features.get.queryOptions().queryKey)
          ?.enable_knowledge_fs ?? false
      void prefetchDatasetsRouteQueries(queryClient, {
        searchParams: parsed.searchParams,
        enableKnowledgeFs,
      })
      return
    }
    case '/agents': {
      void prefetchAgentsRouteQueries(queryClient, parsed.searchParams)
      return
    }
    case '/skills': {
      void prefetchSkillsRouteQueries(queryClient, parsed.searchParams)
      return
    }
    case '/published-apps': {
      prefetchPublishedAppsRouteQueries(queryClient, parsed.searchParams)
      break
    }
    default:
      break
  }
}
