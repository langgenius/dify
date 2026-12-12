import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { consoleClient } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'

export type DatasetsLookup = {
  datasets: DatasetDetailWithPartialMembersResponse[]
  deletedDatasetIds: string[]
}

export const lookupDatasets = async (datasetIds: string[]): Promise<DatasetsLookup> => {
  const { data: datasets } = await consoleClient.datasets.get({
    query: { page: 1, ids: datasetIds },
  })
  const listedIds = new Set(datasets.map((dataset) => dataset.id))
  const unlistedIds = datasetIds.filter((id) => !listedIds.has(id))
  // The list hides datasets the viewer cannot see; only a 404 from the detail endpoint proves deletion.
  const probes = await Promise.allSettled(
    unlistedIds.map((id) => consoleClient.datasets.byDatasetId.get({ params: { dataset_id: id } })),
  )
  const deletedDatasetIds = unlistedIds.filter((_, index) => {
    const probe = probes[index]
    return probe?.status === 'rejected' && isNotFoundError(probe.reason)
  })
  return { datasets, deletedDatasetIds }
}
