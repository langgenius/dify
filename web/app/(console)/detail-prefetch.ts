import { dehydrate, noop } from '@tanstack/react-query'
import { cache } from 'react'
import { getQueryClient } from '@/app/get-query-client'
import { consoleQuery } from '@/service/console'
import { resolveServerConsoleApiUrl } from '@/service/console/server'
import { requireServerConsoleWorkspace } from './workspace-access'

/** The browser repeats a failed detail request and redirects on these, so they are not errors here. */
const DETAIL_PREFETCH_EXPECTED_ERROR_STATUSES = [403, 404] as const

async function dehydrateServerQuery(
  apiPath: string | null,
  prefetch: (queryClient: ReturnType<typeof getQueryClient>) => Promise<unknown>,
) {
  const queryClient = getQueryClient()

  if (apiPath && resolveServerConsoleApiUrl(apiPath)) {
    await requireServerConsoleWorkspace()
    await prefetch(queryClient).catch(noop)
  }

  return dehydrate(queryClient)
}

/** Deduplicate per-request SSR prefetch between `@detailSidebar` and `[appId]/layout.tsx`. */
export const prefetchAppDetail = cache((appId: string) =>
  dehydrateServerQuery(appId ? `/apps/${encodeURIComponent(appId)}` : null, (queryClient) =>
    queryClient.query(
      consoleQuery.apps.byAppId.get.queryOptions({
        input: { params: { app_id: appId } },
        context: { expectedErrorStatuses: DETAIL_PREFETCH_EXPECTED_ERROR_STATUSES },
        retry: false,
      }),
    ),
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
