import type { PostTagsData, TagResponse as Tag } from '@dify/contracts/api/console/tags/types.gen'
import type { RouterUtils } from '@orpc/tanstack-query'
import type { QueryClient } from '@tanstack/react-query'
import type { ConsoleClient } from '../index'
import type { ConsolePolicies, ConsoleQuery } from './types'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { invalidateSkillListQueries } from './skills'

// A renamed or deleted tag changes the tag chips on every resource that carries it.
const taggedResources = [
  'apps',
  'agent',
  'externalAgents.get',
  'externalAgents.byAgentId.get',
  'datasets',
  'knowledgeFs',
  'workspaces.current.skills',
]

export function tagPolicies(consoleQuery: ConsoleQuery): ConsolePolicies['tags'] {
  return {
    post: {
      mutationOptions: {
        meta: {
          // The Agent catalog is refreshed below, or after the card's binding writes.
          invalidate: (variables) =>
            (variables as PostTagsData | undefined)?.body?.type !== 'agent',
          alsoInvalidate: ['workspaces.current.skills'],
        },
        onSuccess: async (tag, { body: { type } }, _result, { client, meta }) => {
          const queryKey = consoleQuery.tags.get.queryKey({ input: { query: { type } } })
          if (client.isFetching({ queryKey, exact: true }))
            await client.cancelQueries({ queryKey, exact: true })

          client.setQueryData(
            queryKey,
            (oldTags: Tag[] | undefined) =>
              oldTags && [tag, ...oldTags.filter((item) => item.id !== tag.id)],
          )

          if (type === 'agent') {
            // Card edits refresh the catalog after applying the new bindings.
            if (meta?.deferAgentTagCatalogRefresh) {
              // oxlint-disable-next-line dify/prefer-invalidate-query-keys -- intentionally defers refetch with refetchType: 'none' until card bindings apply
              void client.invalidateQueries({ queryKey, refetchType: 'none' })
            } else {
              void invalidateQueryKeys(client, [queryKey])
            }
          }
        },
      },
    },
    byTagId: {
      patch: {
        mutationOptions: {
          meta: { alsoInvalidate: taggedResources },
          onSuccess: async (updatedTag, variables, _onMutateResult, context) => {
            const queryKey = consoleQuery.tags.get.key({ type: 'query' })
            // A catalog read started before the rename must not overwrite it.
            if (context.client.isFetching({ queryKey }))
              await context.client.cancelQueries({ queryKey })
            context.client.setQueriesData({ queryKey }, (oldTags: Tag[] | undefined) => {
              if (!oldTags?.some((tag) => tag.id === variables.params.tag_id)) return
              return oldTags.map((tag) => (tag.id === variables.params.tag_id ? updatedTag : tag))
            })
          },
        },
      },
      delete: {
        mutationOptions: {
          meta: { alsoInvalidate: taggedResources },
          onSuccess: async (_data, variables, _onMutateResult, context) => {
            const queryKey = consoleQuery.tags.get.key({ type: 'query' })
            // A catalog read started before the delete must not bring the tag back.
            if (context.client.isFetching({ queryKey }))
              await context.client.cancelQueries({ queryKey })
            context.client.setQueriesData({ queryKey }, (oldTags: Tag[] | undefined) => {
              if (!oldTags?.some((tag) => tag.id === variables.params.tag_id)) return
              return oldTags.filter((tag) => tag.id !== variables.params.tag_id)
            })
          },
        },
      },
    },
  }
}

export function invalidateTaggedResources(
  query: RouterUtils<ConsoleClient>,
  client: QueryClient,
  type: Tag['type'],
  targetId?: string,
) {
  if (type === 'agent') {
    return invalidateQueryKeys(client, [
      query.agent.get.key(),
      query.agent.inviteOptions.get.key(),
      query.agent.byAgentId.get.key(
        targetId ? { input: { params: { agent_id: targetId } } } : undefined,
      ),
      query.externalAgents.get.key(),
      query.externalAgents.byAgentId.get.key(
        targetId ? { input: { params: { agent_id: targetId } } } : undefined,
      ),
    ])
  }
  if (type === 'app')
    return invalidateQueryKeys(client, [
      query.apps.get.key(),
      query.apps.starred.get.key(),
      query.apps.recent.get.key(),
    ])
  if (type === 'skill') return invalidateSkillListQueries(query, client)
}
