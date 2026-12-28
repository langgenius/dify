import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { AgentKnowledgeRetrievalItem } from '@/features/agent-v2/agent-composer/form-state'
import { consoleQuery } from '@/service/console'

type SpaceInfiniteData = {
  pages?: Array<{ data?: KnowledgeFsSpaceListItemResponse[]; has_more?: boolean }>
}

export const canBindSpace = (space: KnowledgeFsSpaceListItemResponse) =>
  space.state === 'active' &&
  space.technical_status === 'available' &&
  space.permission_keys.includes('knowledge_space_read') &&
  space.permission_keys.includes('knowledge_space_query')

const UNFILTERED_SPACES_KEY = consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
  input: (pageParam) => ({ query: { limit: 50, page: pageParam } }),
  initialPageParam: 1,
  getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
}).queryKey

function getCompleteUnfilteredUpdatedAt(queryClient: QueryClient): number {
  const state = queryClient.getQueryState<SpaceInfiniteData>(UNFILTERED_SPACES_KEY)
  if (!state || state.status !== 'success') return -1
  const pages = state.data?.pages
  if (!pages || pages.length === 0) return -1
  const lastPage = pages.at(-1)
  if (!lastPage || lastPage.has_more) return -1
  return state.dataUpdatedAt
}

function getLatestCachedSpace(
  queryClient: QueryClient,
  controlSpaceId: string,
  minUpdatedAt: number,
): KnowledgeFsSpaceListItemResponse | undefined {
  let latestSpace: KnowledgeFsSpaceListItemResponse | undefined
  let latestUpdatedAt = minUpdatedAt - 1
  for (const [queryKey, data] of queryClient.getQueriesData<SpaceInfiniteData>({
    queryKey: consoleQuery.knowledgeFs.spaces.get.key({ type: 'infinite' }),
  })) {
    const updatedAt = queryClient.getQueryState(queryKey)?.dataUpdatedAt ?? 0
    if (updatedAt < minUpdatedAt || updatedAt < latestUpdatedAt) continue
    const match = data?.pages
      ?.flatMap((page) => page.data ?? [])
      .find((space) => space.control_space_id === controlSpaceId)
    if (match) {
      latestSpace = match
      latestUpdatedAt = updatedAt
    }
  }
  return latestSpace
}

export const isSpaceUnavailable = ({
  item,
  spacesById,
  queryClient,
  query,
  isFiltered = false,
}: {
  item: AgentKnowledgeRetrievalItem
  spacesById: Map<string, KnowledgeFsSpaceListItemResponse>
  queryClient?: QueryClient
  query: {
    isPending: boolean
    isError: boolean
    isPlaceholderData?: boolean
    hasNextPage: boolean
    dataUpdatedAt?: number
  }
  isFiltered?: boolean
}) => {
  if (!item.controlSpaceId) return false
  if (item.isMissing) return true

  const isCurrentCompleteUnfiltered =
    !isFiltered &&
    !query.isPending &&
    !query.isError &&
    !query.isPlaceholderData &&
    !query.hasNextPage
  const completeUnfilteredUpdatedAt = Math.max(
    isCurrentCompleteUnfiltered ? (query.dataUpdatedAt ?? 0) : -1,
    queryClient ? getCompleteUnfilteredUpdatedAt(queryClient) : -1,
  )

  // Any complete unfiltered catalog supersedes older search caches; only strictly newer cache entries can override absence.
  if (queryClient) {
    const latestCached = getLatestCachedSpace(
      queryClient,
      item.controlSpaceId,
      completeUnfilteredUpdatedAt >= 0 ? completeUnfilteredUpdatedAt : 0,
    )
    if (latestCached) return !canBindSpace(latestCached)
    if (completeUnfilteredUpdatedAt >= 0) return true
    return false
  }

  const space = spacesById.get(item.controlSpaceId)
  if (space) return !canBindSpace(space)
  return isCurrentCompleteUnfiltered
}
