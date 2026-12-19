import { dehydrate, noop } from '@tanstack/react-query'
import { cache } from 'react'
import { getQueryClient } from '@/app/get-query-client'
import { API_PREFIX } from '@/config'
import { consoleQuery } from '@/service/console'
import { resolveServerConsoleApiUrl } from '@/service/console/server'

/** The browser repeats a failed detail request and redirects on these, so they are not errors here. */
const DETAIL_PREFETCH_EXPECTED_ERROR_STATUSES = [403, 404] as const

async function dehydrateServerQuery(
  apiPath: string | null,
  prefetch: (queryClient: ReturnType<typeof getQueryClient>, apiUrl: string) => Promise<unknown>,
) {
  const queryClient = getQueryClient()

  const apiUrl = apiPath && resolveServerConsoleApiUrl(apiPath)
  if (apiUrl) await prefetch(queryClient, apiUrl).catch(noop)

  return dehydrate(queryClient)
}

/** Deduplicate per-request SSR prefetch between `@detailSidebar` and `[appId]/layout.tsx`. */
export const prefetchAppDetail = cache((appId: string) =>
  dehydrateServerQuery(
    appId ? `/apps/${encodeURIComponent(appId)}` : null,
    async (queryClient, apiUrl) => {
      const options = consoleQuery.apps.byAppId.get.queryOptions({
        input: { params: { app_id: appId } },
        context: { expectedErrorStatuses: DETAIL_PREFETCH_EXPECTED_ERROR_STATUSES },
        retry: false,
      })
      const app = await queryClient.query(options)

      // Without public URL overrides the API derives access links from the request host.
      // Let the browser fetch them via its own console route if they reflect the SSR transport.
      const serverOrigin = new URL(apiUrl).origin
      if (serverOrigin === URL.parse(API_PREFIX)?.origin) return

      const links = [app.api_base_url, app.site?.app_base_url]
      if (links.some((link) => link && URL.parse(link)?.origin === serverOrigin))
        queryClient.removeQueries({ queryKey: options.queryKey, exact: true })
    },
  ),
)

/** Deduplicate per-request SSR prefetch between `@detailSidebar` and `[datasetId]/layout.tsx`. */
export const prefetchDatasetDetail = cache((datasetId: string) =>
  dehydrateServerQuery(
    datasetId ? `/datasets/${encodeURIComponent(datasetId)}` : null,
    (queryClient) =>
      queryClient.query(
        consoleQuery.datasets.byDatasetId.get.queryOptions({
          input: { params: { dataset_id: datasetId } },
          context: { expectedErrorStatuses: DETAIL_PREFETCH_EXPECTED_ERROR_STATUSES },
          retry: false,
        }),
      ),
  ),
)
