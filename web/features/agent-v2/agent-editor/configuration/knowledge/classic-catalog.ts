import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { AgentKnowledgeRetrievalItem } from '@/features/agent-v2/agent-composer/form-state'
import { useInfiniteQuery } from '@tanstack/react-query'
import { v4 as uuid4 } from 'uuid'
import { getMultipleRetrievalConfig } from '@/app/components/workflow/nodes/knowledge-retrieval/utils'
import { DATASET_DEFAULT } from '@/config'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'

export type ClassicCatalogEntry =
  | { kind: 'binding'; rowKey: string; item: AgentKnowledgeRetrievalItem }
  | { kind: 'dataset'; rowKey: string; dataset: DatasetDetailWithPartialMembersResponse }

const datasetIdsOf = (item: AgentKnowledgeRetrievalItem) =>
  (item.selectedDatasets ?? item.datasetRefs ?? []).flatMap((dataset) =>
    dataset.id ? [dataset.id] : [],
  )

export function createClassicBinding(
  dataset: DatasetDetailWithPartialMembersResponse,
  existingBindings: AgentKnowledgeRetrievalItem[],
): AgentKnowledgeRetrievalItem {
  const baseName = dataset.name.trim() || dataset.name
  let name = baseName
  let suffix = 2
  while (
    existingBindings.some(
      (item) => item.name?.trim().toLocaleLowerCase() === name.toLocaleLowerCase(),
    )
  )
    name = `${baseName} (${suffix++})`
  return {
    id: uuid4(),
    name,
    description: dataset.description ?? '',
    selectedDatasets: [dataset],
    queryMode: 'agent',
    multipleRetrievalConfig: getMultipleRetrievalConfig(
      { top_k: DATASET_DEFAULT.top_k, score_threshold: null, reranking_enable: false },
      [dataset],
      [],
    ),
  }
}

export function useClassicKnowledgeCatalog({
  initialBindings,
  addedClassic,
  keyword,
}: {
  initialBindings: AgentKnowledgeRetrievalItem[]
  addedClassic: AgentKnowledgeRetrievalItem[]
  keyword: string
}) {
  const query = useInfiniteQuery(
    consoleQuery.datasets.get.infiniteOptions({
      input: (page: number) => ({
        query: { page, limit: 50, ...(keyword ? { keyword } : {}) },
      }),
      initialPageParam: 1,
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      placeholderData: keepPreviousDataForKey(consoleQuery.datasets.get.key({ type: 'infinite' })),
      meta: { errorToast: false },
    }),
  )

  const savedClassic = initialBindings.filter((item) => !item.controlSpaceId)
  const boundIds = new Set([...savedClassic, ...addedClassic].flatMap(datasetIdsOf))
  const catalog =
    query.data?.pages
      .flatMap((page) => page.data)
      .filter((dataset) => dataset.indexing_technique || dataset.provider === 'external') ?? []
  const catalogIds = new Set(catalog.map((dataset) => dataset.id))
  const normalizedKeyword = keyword.toLocaleLowerCase()
  const matchesBinding = (item: AgentKnowledgeRetrievalItem) => {
    if (!normalizedKeyword) return true
    if ((item.name ?? '').toLocaleLowerCase().includes(normalizedKeyword)) return true
    if ((item.description ?? '').toLocaleLowerCase().includes(normalizedKeyword)) return true
    return datasetIdsOf(item).some((id) => catalogIds.has(id))
  }

  // Saved sets lead the list. A set created in this dialog keeps the dataset's rowKey
  // so ticking or unticking a row never remounts it or shifts it under the pointer.
  const addedByOriginDataset = new Map<string, AgentKnowledgeRetrievalItem>()
  for (const item of addedClassic) {
    const origin = datasetIdsOf(item)[0]
    if (origin) addedByOriginDataset.set(origin, item)
  }
  const placed = new Set<string>()
  const entries: ClassicCatalogEntry[] = [
    ...savedClassic
      .filter(matchesBinding)
      .map((item) => ({ kind: 'binding' as const, rowKey: `binding:${item.id}`, item })),
    ...catalog.flatMap((dataset): ClassicCatalogEntry[] => {
      const added = addedByOriginDataset.get(dataset.id)
      if (added && !placed.has(added.id)) {
        placed.add(added.id)
        return [{ kind: 'binding', rowKey: `dataset:${dataset.id}`, item: added }]
      }
      return boundIds.has(dataset.id)
        ? []
        : [{ kind: 'dataset', rowKey: `dataset:${dataset.id}`, dataset }]
    }),
  ]
  for (const item of addedClassic) {
    if (!placed.has(item.id) && matchesBinding(item))
      entries.push({ kind: 'binding', rowKey: `binding:${item.id}`, item })
  }

  return { query, entries }
}
