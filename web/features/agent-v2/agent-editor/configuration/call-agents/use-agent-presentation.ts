import type { CallTargetIdentity } from '@dify/contracts/api/console/agent/types.gen'
import { skipToken, useQuery } from '@tanstack/react-query'
import { toExternalAgentListItem } from '@/features/agent-v2/external-agent/model'
import { consoleQuery } from '@/service/console'

export function useCallAgentPresentation({ kind, id }: CallTargetIdentity, name?: string | null) {
  // Rows and prompt mentions share the same roster page. A mention can retain an old name.
  const roster = useQuery(
    consoleQuery.agent.inviteOptions.get.queryOptions({
      input: kind === 'dify' && name ? { query: { limit: 100 } } : skipToken,
      select: (page) => ({
        agent: page.data.find((agent) => agent.id === id),
        hasMore: page.has_more,
      }),
      meta: { errorToast: false },
    }),
  ).data
  // Look up only missing IDs in larger workspaces, without loading the entire directory.
  const native = roster?.agent
  const detail = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: roster?.hasMore && !native ? { params: { agent_id: id } } : skipToken,
      meta: { errorToast: false },
      retry: false,
    }),
  ).data
  const external = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: kind === 'external' && name ? { params: { agent_id: id } } : skipToken,
      select: ({ asset }) => toExternalAgentListItem(asset),
      meta: { errorToast: false },
    }),
  ).data

  return {
    role: native?.role || detail?.role || external?.role,
    icon: native ? { ...native, icon_url: native.icon } : (detail ?? external?.icon),
  }
}
