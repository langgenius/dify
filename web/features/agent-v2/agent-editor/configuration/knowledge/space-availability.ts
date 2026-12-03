import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { AgentKnowledgeRetrievalItem } from '@/features/agent-v2/agent-composer/form-state'

export const canBindSpace = (space: KnowledgeFsSpaceListItemResponse) =>
  space.state === 'active' &&
  space.technical_status === 'available' &&
  space.permission_keys.includes('knowledge_space_read') &&
  space.permission_keys.includes('knowledge_space_query')

export const isSpaceUnavailable = ({
  item,
  spacesById,
  query,
  isFiltered = false,
}: {
  item: AgentKnowledgeRetrievalItem
  spacesById: Map<string, KnowledgeFsSpaceListItemResponse>
  query: {
    isPending: boolean
    isError: boolean
    isPlaceholderData?: boolean
    hasNextPage: boolean
  }
  isFiltered?: boolean
}) => {
  if (!item.controlSpaceId) return false
  if (item.isMissing) return true
  const space = spacesById.get(item.controlSpaceId)
  if (space) return !canBindSpace(space)
  return (
    !query.isPending &&
    !query.isError &&
    !query.isPlaceholderData &&
    !query.hasNextPage &&
    !isFiltered
  )
}
