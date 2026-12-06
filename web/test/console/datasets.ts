import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import { getDefaultDocumentListQuery } from '@/app/components/datasets/documents/status-filter'
import { consoleQuery } from '@/service/console'

/** Seeds the destination queries prefetched by `DatasetCard` on hover or focus intent. */
export function seedDatasetCardPrefetch(
  queryClient: QueryClient,
  dataset: DatasetDetailWithPartialMembersResponse,
) {
  queryClient.setQueryData(
    consoleQuery.datasets.byDatasetId.get.queryKey({
      input: { params: { dataset_id: dataset.id } },
    }),
    dataset,
  )
  if (
    dataset.provider !== 'external' &&
    !(dataset.runtime_mode === 'rag_pipeline' && !dataset.is_published)
  ) {
    queryClient.setQueryData(
      consoleQuery.datasets.byDatasetId.documents.get.queryKey({
        input: {
          params: { dataset_id: dataset.id },
          query: getDefaultDocumentListQuery(),
        },
      }),
      {
        data: [],
        total: 0,
        page: 1,
        limit: 10,
        has_more: false,
      },
    )
  }
}
