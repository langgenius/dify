import type { QueryClient } from '@tanstack/react-query'
import type { ConsolePolicies, ConsoleQuery } from './types'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { refreshAgentTagCatalogs } from './shared'

// BYOA editors refresh their affected reads and test sessions reconcile their own state.
const managedRefresh = { retry: false, meta: { invalidate: false } } as const

function refreshCallAgentCatalogs(consoleQuery: ConsoleQuery, client: QueryClient) {
  return invalidateQueryKeys(client, [
    consoleQuery.agent.byAgentId.composer.callAgents.key(),
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.key(),
  ])
}

export function externalAgentPolicies(
  consoleQuery: ConsoleQuery,
): Pick<ConsolePolicies, 'externalAgents' | 'externalAgentTests' | 'externalAgentInvocations'> {
  return {
    externalAgents: {
      post: {
        mutationOptions: {
          ...managedRefresh,
          onSuccess: (_data, _variables, _onMutateResult, { client }) => {
            void refreshCallAgentCatalogs(consoleQuery, client)
          },
          onSettled: (_data, _error, _variables, _onMutateResult, { client }) =>
            invalidateQueryKeys(client, [consoleQuery.externalAgents.get.key()]),
        },
      },
      verify: { post: { mutationOptions: { ...managedRefresh, gcTime: 0 } } },
      byAgentId: {
        get: { queryOptions: { retry: false } },
        info: {
          patch: {
            mutationOptions: {
              ...managedRefresh,
              onSettled: (_data, _error, variables, _onMutateResult, { client }) =>
                invalidateQueryKeys(client, [
                  consoleQuery.externalAgents.get.key(),
                  consoleQuery.externalAgents.byAgentId.get.queryKey({
                    input: { params: variables.params },
                  }),
                ]),
            },
          },
        },
        connection: {
          put: {
            mutationOptions: {
              ...managedRefresh,
              onSettled: (_data, _error, variables, _onMutateResult, { client }) => {
                // A lost response can follow a committed connection change.
                void refreshCallAgentCatalogs(consoleQuery, client)
                return invalidateQueryKeys(client, [
                  consoleQuery.externalAgents.get.key(),
                  consoleQuery.externalAgents.byAgentId.get.queryKey({
                    input: { params: variables.params },
                  }),
                  consoleQuery.externalAgents.byAgentId.references.get.queryKey({
                    input: { params: variables.params },
                  }),
                  consoleQuery.externalAgents.capabilities.get.queryKey({
                    input: { query: { agent_id: variables.params.agent_id } },
                  }),
                ])
              },
            },
          },
        },
        enabled: {
          put: {
            mutationOptions: {
              ...managedRefresh,
              onSettled: (_data, _error, variables, _onMutateResult, { client }) => {
                void refreshCallAgentCatalogs(consoleQuery, client)
                return invalidateQueryKeys(client, [
                  consoleQuery.externalAgents.get.key(),
                  consoleQuery.externalAgents.byAgentId.get.queryKey({
                    input: { params: variables.params },
                  }),
                ])
              },
            },
          },
        },
        tracing: {
          put: {
            mutationOptions: {
              ...managedRefresh,
              onSettled: (_data, _error, variables, _onMutateResult, { client }) =>
                invalidateQueryKeys(client, [
                  consoleQuery.externalAgents.byAgentId.get.queryKey({
                    input: { params: variables.params },
                  }),
                ]),
            },
          },
        },
        delete: {
          mutationOptions: {
            ...managedRefresh,
            onSettled: async (_data, error, variables, _onMutateResult, { client }) => {
              const input = { params: variables.params }
              const list = consoleQuery.externalAgents.get.key()
              const details = [
                consoleQuery.externalAgents.byAgentId.get.queryKey({ input }),
                consoleQuery.externalAgents.byAgentId.references.get.queryKey({ input }),
              ]
              void refreshCallAgentCatalogs(consoleQuery, client)
              void refreshAgentTagCatalogs(consoleQuery, client)
              if (error) {
                await invalidateQueryKeys(client, [list, ...details])
              } else {
                // Detail requests for a deleted Agent would return 404 while its page closes.
                await Promise.all([
                  invalidateQueryKeys(client, [list]),
                  invalidateQueryKeys(client, details, { refetchType: 'none' }),
                ])
              }
            },
          },
        },
        tests: {
          post: { mutationOptions: { ...managedRefresh, gcTime: 0 } },
          byInvocationId: {
            get: { queryOptions: { retry: false, gcTime: 0 } },
            cancel: { post: { mutationOptions: managedRefresh } },
          },
        },
        testFiles: {
          post: { mutationOptions: managedRefresh },
          pasteLink: { post: { mutationOptions: managedRefresh } },
          byLeaseId: { delete: { mutationOptions: managedRefresh } },
        },
        tracingConfig: {
          byProvider: {
            put: {
              mutationOptions: {
                ...managedRefresh,
                onSettled: (_data, _error, _variables, _onMutateResult, { client }) =>
                  invalidateQueryKeys(client, [
                    consoleQuery.externalAgents.byAgentId.tracingConfig.key(),
                  ]),
              },
            },
            delete: {
              mutationOptions: {
                ...managedRefresh,
                onSettled: (_data, _error, _variables, _onMutateResult, { client }) =>
                  invalidateQueryKeys(client, [
                    consoleQuery.externalAgents.byAgentId.tracingConfig.key(),
                  ]),
              },
            },
          },
        },
      },
    },
    // Leaving releases the departing test session’s files without changing cached queries.
    externalAgentTests: { leavePage: { post: { mutationOptions: managedRefresh } } },
    externalAgentInvocations: {
      byInvocationId: {
        trace: {
          get: { queryOptions: { retry: false, gcTime: 0 } },
          steps: { byStepKey: { get: { queryOptions: { retry: false, gcTime: 0 } } } },
        },
      },
    },
  }
}
