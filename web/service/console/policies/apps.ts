import type { AgentAppDetailWithSite } from '@dify/contracts/api/console/agent/types.gen'
import type {
  AppPagination,
  AppPartial,
  GetAppsStarredData,
} from '@dify/contracts/api/console/apps/types.gen'
import type { RouterUtils } from '@orpc/tanstack-query'
import type { InfiniteData, QueryClient, QueryKey } from '@tanstack/react-query'
import type { ConsoleClient } from '../index'
import type { ConsolePolicies, ConsoleQuery } from './types'
import { isDefinedError } from '@orpc/client'
import {
  markAppDeletionFailed,
  markAppDeletionStarted,
  markAppDeletionSucceeded,
} from '@/service/app-deletion'
import { getHttpErrorStatus } from '@/service/http-error'
import { beginOptimisticSequence, isLatestOptimisticSequence } from '@/service/optimistic-sequence'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import {
  syncAppWorkflowVersionCaches,
  syncWorkflowDeploymentCaches,
} from '../workflow-version-cache'
import { addCreatedKeyToLists } from './shared'

// Readers of an app's published workflow outside the apps domain: evaluation metrics and
// workflow pickers, roster agents that reference the workflow, and multi-environment deployments.
const publishedWorkflowReaders = [
  'byEvaluateTargetType',
  'workspaces.current.availableEvaluationWorkflows',
  'agent',
  'enterprise.appDeploy',
]

export function appPolicies(consoleQuery: ConsoleQuery): ConsolePolicies['apps'] {
  return {
    post: {
      mutationOptions: {
        meta: { alsoInvalidate: ['features'] },
        // Waits for the app list the new app appears in.
        onSuccess: (_data, _variables, _onMutateResult, context) =>
          invalidateQueryKeys(context.client, [consoleQuery.apps.get.key()]),
      },
    },
    imports: {
      post: {
        mutationOptions: {
          // An import can create a roster agent's app and uses app quota.
          meta: { alsoInvalidate: ['features', 'agent'] },
          // Waits for the app list the imported app appears in.
          onSuccess: (data, _variables, _onMutateResult, context) => {
            if (data.status !== 'completed' && data.status !== 'completed-with-warnings') return
            return invalidateQueryKeys(context.client, [consoleQuery.apps.get.key()])
          },
        },
      },
      byImportId: {
        confirm: {
          post: {
            mutationOptions: {
              meta: { alsoInvalidate: ['features', 'agent'] },
              // Waits for the app list the imported app appears in.
              onSuccess: (data, _variables, _onMutateResult, context) => {
                if (data.status !== 'completed' && data.status !== 'completed-with-warnings') return
                return invalidateQueryKeys(context.client, [consoleQuery.apps.get.key()])
              },
            },
          },
        },
      },
    },
    byAppId: {
      workflow: {
        comments: {
          // Collaborators change comments while the editor is closed, and their live
          // updates reach only an open editor, so every mount reads comments again. While
          // open, live updates keep them current; a read on window focus could land on an
          // optimistic write.
          get: { queryOptions: { staleTime: 0, refetchOnWindowFocus: false } },
          byCommentId: {
            get: { queryOptions: { staleTime: 0, refetchOnWindowFocus: false } },
            resolve: {
              post: {
                // Resolving shows at once, on the thread and on the canvas: a thread resolved
                // while resolved ones are hidden closes and its marker goes. Reads running for
                // the comment are stopped first, and a failed resolve puts both back.
                mutationOptions: {
                  onMutate: async ({ params }, context) => {
                    await setCommentResolved(consoleQuery, context.client, params, {
                      resolved: true,
                    })
                  },
                  onError: async (_error, { params }, _result, context) => {
                    await setCommentResolved(consoleQuery, context.client, params, {
                      resolved: false,
                    })
                  },
                  onSuccess: async (result, { params }, _result, context) => {
                    await setCommentResolved(consoleQuery, context.client, params, {
                      resolved: result.resolved,
                      resolved_at: result.resolved_at,
                      resolved_by: result.resolved_by,
                    })
                  },
                },
              },
            },
          },
        },
      },
      // An annotation added from a chat answer can land while the annotation page is
      // still loading its first list, so refreshes cancel that pre-write load. Writes wait
      // for the annotation list and count (their primary source); the quota refreshes in the
      // background, so adding from a chat answer does not wait for it.
      annotations: {
        byAnnotationId: {
          post: {
            mutationOptions: {
              onSettled: (_data, error, { params }, _result, { client }) => {
                if (error) return
                // Waits for the annotation list and count it edits.
                return invalidateQueryKeys(client, [annotationListKey(consoleQuery, params.app_id)])
              },
            },
          },
          delete: {
            mutationOptions: {
              meta: { alsoInvalidate: ['features'] },
              onSettled: (_data, error, { params }, _result, { client }) => {
                if (error) return
                return invalidateQueryKeys(client, [annotationListKey(consoleQuery, params.app_id)])
              },
            },
          },
        },
        post: {
          mutationOptions: {
            meta: { alsoInvalidate: ['features'] },
            onSettled: (_data, error, { params }, _result, { client }) => {
              if (error) return
              return invalidateQueryKeys(client, [annotationListKey(consoleQuery, params.app_id)])
            },
          },
        },
        // Batch delete and clear all free annotation quota, like a single delete.
        delete: {
          mutationOptions: {
            meta: { alsoInvalidate: ['features'] },
            onSettled: (_data, error, { params }, _result, { client }) => {
              if (error) return
              return invalidateQueryKeys(client, [annotationListKey(consoleQuery, params.app_id)])
            },
          },
        },
      },
      traceRuns: {
        bySourceKind: {
          bySourceId: {
            // Optional external trace link; the row hides when its status cannot load.
            get: { queryOptions: { meta: { errorToast: false }, retry: false } },
          },
        },
      },
      workflowRuns: {
        tasks: {
          byTaskId: {
            stop: {
              post: {
                mutationOptions: {
                  // A failed response can still follow an accepted stop request. Waits for the
                  // run histories and details the stopped run is read from.
                  onSettled: (_data, _error, variables, _result, context) => {
                    const input = { params: { app_id: variables.params.app_id } }
                    return invalidateQueryKeys(context.client, [
                      consoleQuery.apps.byAppId.workflowRuns.key({ input }),
                      consoleQuery.apps.byAppId.advancedChat.workflowRuns.key({ input }),
                    ])
                  },
                },
              },
            },
          },
        },
      },
      // Tracing reloads run in the background: a saved status is written into the cache, and
      // the provider dialog closes without waiting for the configs to reload.
      trace: {
        post: {
          mutationOptions: {
            onSuccess: async (_data, variables, _result, context) => {
              const queryKey = consoleQuery.apps.byAppId.trace.get.queryKey({
                input: { params: variables.params },
              })
              if (context.client.isFetching({ queryKey, exact: true }))
                await context.client.cancelQueries({ queryKey, exact: true })
              context.client.setQueryData(queryKey, {
                ...variables.body,
                capture_content: variables.body.capture_content ?? false,
                capture_agent: variables.body.capture_agent ?? true,
              })
            },
            // A conflict means another save landed first: reloads what it changed. A saved status
            // is written above and confirmed by a background read.
            onSettled: (_data, error, variables, _result, context) => {
              if (error && getHttpErrorStatus(error) !== 409) return
              const input = { params: variables.params }
              void invalidateQueryKeys(context.client, [
                consoleQuery.apps.byAppId.trace.get.queryKey({ input }),
                ...(error
                  ? [
                      consoleQuery.apps.byAppId.traceConfig.get.key({ input }),
                      consoleQuery.apps.byAppId.traceCapabilities.get.key({ input }),
                    ]
                  : []),
              ])
            },
          },
        },
      },
      traceConfig: {
        post: {
          mutationOptions: {
            onSettled: (_data, error, variables, _result, context) => {
              if (error && getHttpErrorStatus(error) !== 409) return
              const { params } = variables
              // After a conflict the fallback does not run; capabilities reload here.
              if (error)
                void invalidateQueryKeys(context.client, [
                  consoleQuery.apps.byAppId.traceCapabilities.get.key({ input: { params } }),
                ])
              // The provider dialog reopens from this config (and status toggles send the
              // cached status), so the save waits for both reloads.
              return invalidateQueryKeys(context.client, [
                consoleQuery.apps.byAppId.trace.get.queryKey({ input: { params } }),
                consoleQuery.apps.byAppId.traceConfig.get.queryKey({
                  input: { params, query: { tracing_provider: variables.body.tracing_provider } },
                }),
              ])
            },
          },
        },
        patch: {
          mutationOptions: {
            onSettled: (_data, error, variables, _result, context) => {
              if (error && getHttpErrorStatus(error) !== 409) return
              const { params } = variables
              // After a conflict the fallback does not run; capabilities reload here.
              if (error)
                void invalidateQueryKeys(context.client, [
                  consoleQuery.apps.byAppId.traceCapabilities.get.key({ input: { params } }),
                ])
              // The provider dialog reopens from this config (and status toggles send the
              // cached status), so the save waits for both reloads.
              return invalidateQueryKeys(context.client, [
                consoleQuery.apps.byAppId.trace.get.queryKey({ input: { params } }),
                consoleQuery.apps.byAppId.traceConfig.get.queryKey({
                  input: { params, query: { tracing_provider: variables.body.tracing_provider } },
                }),
              ])
            },
          },
        },
        delete: {
          mutationOptions: {
            onSettled: (_data, error, variables, _result, context) => {
              if (error && getHttpErrorStatus(error) !== 409) return
              const { params } = variables
              // After a conflict the fallback does not run; capabilities reload here.
              if (error)
                void invalidateQueryKeys(context.client, [
                  consoleQuery.apps.byAppId.traceCapabilities.get.key({ input: { params } }),
                ])
              // The provider dialog reopens from this config (and status toggles send the
              // cached status), so the save waits for both reloads.
              return invalidateQueryKeys(context.client, [
                consoleQuery.apps.byAppId.trace.get.queryKey({ input: { params } }),
                consoleQuery.apps.byAppId.traceConfig.get.queryKey({
                  input: { params, query: { tracing_provider: variables.query.tracing_provider } },
                }),
              ])
            },
          },
        },
      },
      server: {
        post: {
          mutationOptions: {
            // Waits for the MCP server it saves.
            onSuccess: (_data, { params }, _result, { client }) =>
              invalidateQueryKeys(client, [
                consoleQuery.apps.byAppId.server.get.queryKey({
                  input: { params: { app_id: params.app_id } },
                }),
              ]),
          },
        },
        put: {
          mutationOptions: {
            // Waits for the MCP server it saves.
            onSuccess: (_data, { params }, _result, { client }) =>
              invalidateQueryKeys(client, [
                consoleQuery.apps.byAppId.server.get.queryKey({
                  input: { params: { app_id: params.app_id } },
                }),
              ]),
          },
        },
        refresh: {
          post: {
            mutationOptions: {
              onSuccess: async (server, { params }, _result, { client }) => {
                const queryKey = consoleQuery.apps.byAppId.server.get.queryKey({
                  input: { params: { app_id: params.app_id } },
                })
                if (client.isFetching({ queryKey, exact: true }))
                  await client.cancelQueries({ queryKey, exact: true })
                client.setQueryData(queryKey, (previous) =>
                  previous?.id === server.id
                    ? { ...previous, server_code: server.server_code }
                    : server,
                )
                void invalidateQueryKeys(client, [queryKey], { exact: true })
              },
            },
          },
        },
      },
      // The completion log's rating control waits for the conversation that shows the rating.
      feedbacks: {
        post: {
          mutationOptions: {
            onSuccess: (_data, { params }, _result, { client }) =>
              invalidateQueryKeys(client, [
                consoleQuery.apps.byAppId.completionConversations.byConversationId.get.key({
                  input: { params: { app_id: params.app_id } },
                }),
              ]),
          },
        },
      },
      // Shared invalidation uses onSettled so feature-owned onSuccess callbacks can coexist.
      networkAccessGroup: {
        put: {
          mutationOptions: {
            onSuccess: async (data, { params }, _result, { client }) => {
              const queryKey = consoleQuery.apps.byAppId.networkAccessGroup.get.queryKey({
                input: { params: { app_id: params.app_id } },
              })
              if (client.isFetching({ queryKey, exact: true }))
                await client.cancelQueries({ queryKey, exact: true })
              client.setQueryData(queryKey, (current) =>
                current ? { ...current, ...data } : current,
              )
            },
            // A version conflict means another write landed first: waits for the app's binding to
            // reload; the group list refreshes in the background.
            onError: (error, { params }, _result, { client }) => {
              if (!isDefinedError(error) || error.code !== 'network_access_version_conflict') return
              void invalidateQueryKeys(client, [
                consoleQuery.workspaces.current.networkAccessGroups.get.queryKey(),
              ])
              return invalidateQueryKeys(client, [
                consoleQuery.apps.byAppId.networkAccessGroup.get.queryKey({
                  input: { params: { app_id: params.app_id } },
                }),
              ])
            },
            // The binding is written above, so the save does not wait for the group lists.
            meta: { alsoInvalidate: ['workspaces.current.networkAccessGroups'] },
          },
        },
      },
      apiEnable: {
        post: {
          mutationOptions: {
            onSettled: async (data, error, variables, _onMutateResult, context) => {
              if (error || !data) return

              if (
                context.client.isFetching({
                  queryKey: consoleQuery.apps.byAppId.get.queryKey({
                    input: { params: variables.params },
                  }),
                  exact: true,
                })
              )
                await context.client.cancelQueries({
                  queryKey: consoleQuery.apps.byAppId.get.queryKey({
                    input: { params: variables.params },
                  }),
                  exact: true,
                })
              context.client.setQueryData(
                consoleQuery.apps.byAppId.get.queryKey({ input: { params: variables.params } }),
                (detail) =>
                  detail
                    ? { ...detail, enable_api: data.enable_api, updated_at: data.updated_at }
                    : undefined,
              )

              void invalidateQueryKeys(context.client, [
                consoleQuery.apps.byAppId.get.queryKey({
                  input: { params: variables.params },
                }),
              ])
            },
          },
        },
      },
      delete: {
        mutationOptions: {
          meta: { alsoInvalidate: ['features'] },
          onMutate: ({ params }) => markAppDeletionStarted(params.app_id),
          onError: (_error, { params }) => markAppDeletionFailed(params.app_id),
          onSuccess: (_data, { params }, _onMutateResult, context) => {
            markAppDeletionSucceeded(params.app_id)
            // The app list's delete dialog stays open until both lists drop the app, then
            // moves focus to the card next to it.
            return invalidateQueryKeys(context.client, [
              consoleQuery.apps.get.key(),
              consoleQuery.apps.starred.get.key(),
            ])
          },
        },
      },
      put: {
        mutationOptions: {
          onSuccess: async (data, variables, _onMutateResult, context) => {
            const detailKey = consoleQuery.apps.byAppId.get.queryKey({
              input: { params: variables.params },
            })
            if (context.client.isFetching({ queryKey: detailKey, exact: true }))
              await context.client.cancelQueries({ queryKey: detailKey, exact: true })
            context.client.setQueryData(detailKey, data)
            // The detail is written above; waits for the app lists it edits.
            return invalidateQueryKeys(context.client, [
              consoleQuery.apps.get.key(),
              consoleQuery.apps.starred.get.key(),
            ])
          },
        },
      },
      // An agent's web app is its app's site: the agent detail shows the same switch and code.
      siteEnable: {
        post: {
          mutationOptions: {
            meta: { alsoInvalidate: ['agent'] },
            onSettled: async (data, error, variables, _onMutateResult, context) => {
              if (error || !data) return

              if (
                context.client.isFetching({
                  queryKey: consoleQuery.apps.byAppId.get.queryKey({
                    input: { params: variables.params },
                  }),
                  exact: true,
                })
              )
                await context.client.cancelQueries({
                  queryKey: consoleQuery.apps.byAppId.get.queryKey({
                    input: { params: variables.params },
                  }),
                  exact: true,
                })
              await updateAgentsOfApp(
                consoleQuery,
                context.client,
                variables.params.app_id,
                (agent) => ({
                  ...agent,
                  enable_site: data.enable_site,
                  updated_at: data.updated_at,
                  updated_by: data.updated_by,
                }),
              )

              context.client.setQueryData(
                consoleQuery.apps.byAppId.get.queryKey({ input: { params: variables.params } }),
                (detail) =>
                  detail
                    ? { ...detail, enable_site: data.enable_site, updated_at: data.updated_at }
                    : undefined,
              )

              void invalidateQueryKeys(context.client, [
                consoleQuery.apps.byAppId.get.queryKey({
                  input: { params: variables.params },
                }),
              ])
            },
          },
        },
      },
      site: {
        post: {
          mutationOptions: {
            // An agent's web app is its app's site.
            meta: { alsoInvalidate: ['agent'] },
            // Waits for the app detail the site settings are read from.
            onSettled: (_data, error, variables, _onMutateResult, context) => {
              if (error) return
              return invalidateQueryKeys(context.client, [
                consoleQuery.apps.byAppId.get.queryKey({
                  input: { params: variables.params },
                }),
              ])
            },
          },
        },
        accessTokenReset: {
          post: {
            mutationOptions: {
              meta: { alsoInvalidate: ['agent'] },
              onSettled: async (data, error, variables, _onMutateResult, context) => {
                if (error || !data) return

                if (
                  context.client.isFetching({
                    queryKey: consoleQuery.apps.byAppId.get.queryKey({
                      input: { params: variables.params },
                    }),
                    exact: true,
                  })
                )
                  await context.client.cancelQueries({
                    queryKey: consoleQuery.apps.byAppId.get.queryKey({
                      input: { params: variables.params },
                    }),
                    exact: true,
                  })
                await updateAgentsOfApp(
                  consoleQuery,
                  context.client,
                  variables.params.app_id,
                  (agent) =>
                    agent.site
                      ? {
                          ...agent,
                          site: {
                            ...agent.site,
                            code: data.code ?? agent.site.code,
                            access_token: data.code ?? agent.site.access_token,
                          },
                        }
                      : agent,
                )

                const { code } = data
                if (code !== undefined) {
                  context.client.setQueryData(
                    consoleQuery.apps.byAppId.get.queryKey({
                      input: { params: variables.params },
                    }),
                    (detail) =>
                      detail?.site
                        ? {
                            ...detail,
                            site: { ...detail.site, code, access_token: code },
                          }
                        : detail,
                  )
                }

                void invalidateQueryKeys(context.client, [
                  consoleQuery.apps.byAppId.get.queryKey({
                    input: { params: variables.params },
                  }),
                ])
              },
            },
          },
        },
      },
      convertToWorkflow: {
        post: {
          mutationOptions: {
            // Waits for the app list the converted app appears in.
            onSuccess: (_data, _variables, _onMutateResult, context) =>
              invalidateQueryKeys(context.client, [consoleQuery.apps.get.key()]),
          },
        },
      },
      copy: {
        post: {
          mutationOptions: {
            meta: { alsoInvalidate: ['features'] },
            // Waits for the app list the copy appears in.
            onSuccess: (data, _variables, _onMutateResult, context) => {
              if (!('mode' in data)) return
              return invalidateQueryKeys(context.client, [consoleQuery.apps.get.key()])
            },
          },
        },
      },
      // Optimistically update `is_starred` and the starred list on toggle, roll back on error,
      // and keep the mutation pending until visible app lists reload after the latest toggle.
      star: {
        delete: starMutationPolicy(consoleQuery, false),
        post: starMutationPolicy(consoleQuery, true),
      },
      // Trigger and MCP toggles keep their pending value until the refreshed state lands.
      triggerEnable: {
        post: {
          mutationOptions: {
            onSuccess: (_data, { params }, _result, { client }) =>
              invalidateQueryKeys(client, [
                consoleQuery.apps.byAppId.triggers.get.queryKey({
                  input: { params: { app_id: params.app_id } },
                }),
              ]),
          },
        },
      },
      // Waits for the app detail the model config is read from.
      modelConfig: {
        post: {
          mutationOptions: {
            onSuccess: (_data, { params }, _result, { client }) =>
              invalidateQueryKeys(client, [
                consoleQuery.apps.byAppId.get.queryKey({
                  input: { params: { app_id: params.app_id } },
                }),
              ]),
          },
        },
      },
      workflows: {
        publish: {
          post: {
            mutationOptions: {
              meta: { alsoInvalidate: publishedWorkflowReaders },
              // "Deploy latest" stores the published version from `publish.get` in its
              // flow, so publishing waits for it.
              onSuccess: (_data, { params }, _result, { client }) =>
                invalidateQueryKeys(client, [
                  consoleQuery.apps.byAppId.workflows.publish.get.key({ input: { params } }),
                ]),
            },
          },
          // Same as the default publish: "Deploy latest" and "Edit version" read the published
          // version from `publish.get`, so that one is awaited; the rest refresh in the background.
          evaluation: {
            post: {
              mutationOptions: {
                meta: { alsoInvalidate: publishedWorkflowReaders },
                onSuccess: (_data, { params }, _result, { client }) =>
                  invalidateQueryKeys(client, [
                    consoleQuery.apps.byAppId.workflows.publish.get.key({ input: { params } }),
                  ]),
              },
            },
          },
        },
        convertType: {
          post: {
            mutationOptions: {
              meta: { alsoInvalidate: ['workspaces.current.availableEvaluationWorkflows'] },
              // The publisher's kind switch reads `workflow_kind` from the app detail and
              // stays pending until it reloads, so it cannot re-enable on the old kind.
              onSuccess: (_data, { params }, _result, { client }) =>
                invalidateQueryKeys(client, [
                  consoleQuery.apps.byAppId.get.queryKey({ input: { params } }),
                ]),
            },
          },
        },
        byWorkflowId: {
          patch: {
            mutationOptions: {
              // The environment deployments show the version's name; reads of them the cache
              // sync cancels are refreshed with the rest of the domain.
              meta: { alsoInvalidate: ['enterprise.appDeploy'] },
              onSuccess: async (data, variables, _result, context) => {
                await syncAppWorkflowVersionCaches(
                  context.client,
                  consoleQuery,
                  variables.params.app_id,
                  data,
                )
                const deploymentsKey = await syncWorkflowDeploymentCaches(
                  context.client,
                  consoleQuery,
                  variables.params.app_id,
                  data,
                )
                // The caches above already show the new name, so callers do not wait for reloads.
                const input = { params: { app_id: variables.params.app_id } }
                void invalidateQueryKeys(context.client, [
                  consoleQuery.apps.byAppId.workflows.publish.get.queryKey({ input }),
                  consoleQuery.apps.byAppId.workflows.get.key({ input }),
                  deploymentsKey,
                ])
              },
            },
          },
          delete: {
            mutationOptions: {
              // Reset the version lists so they reload from the first page: the deleted version is gone
              // even if the reload fails, and no stale page can shift the next one. Not awaited, so
              // callers can close their UI as soon as the version is deleted.
              onSuccess: (_data, variables, _result, context) => {
                void context.client.resetQueries({
                  queryKey: consoleQuery.apps.byAppId.workflows.get.key({
                    type: 'infinite',
                    input: { params: { app_id: variables.params.app_id } },
                  }),
                })
              },
            },
          },
        },
        draft: {
          nodes: {
            byNodeId: {
              agentComposer: {
                put: {
                  mutationOptions: {
                    onSuccess: async (composerState, variables, _onMutateResult, context) => {
                      const composerKey =
                        consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey(
                          { input: { params: variables.params } },
                        )
                      if (context.client.isFetching({ queryKey: composerKey, exact: true }))
                        await context.client.cancelQueries({ queryKey: composerKey, exact: true })
                      context.client.setQueryData(composerKey, composerState)
                    },
                  },
                },
                copyFromRoster: {
                  post: {
                    mutationOptions: {
                      onSuccess: async (composerState, variables, _onMutateResult, context) => {
                        const composerKey =
                          consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey(
                            { input: { params: variables.params } },
                          )
                        if (context.client.isFetching({ queryKey: composerKey, exact: true }))
                          await context.client.cancelQueries({ queryKey: composerKey, exact: true })
                        context.client.setQueryData(composerKey, composerState)
                      },
                    },
                  },
                },
                saveToRoster: {
                  post: {
                    mutationOptions: {
                      meta: { alsoInvalidate: ['agent'] },
                      // The composer is written from the response; waits for the roster agent
                      // list and the saved agent's detail.
                      onSuccess: async (composerState, variables, _onMutateResult, context) => {
                        const composerKey =
                          consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey(
                            { input: { params: variables.params } },
                          )
                        if (context.client.isFetching({ queryKey: composerKey, exact: true }))
                          await context.client.cancelQueries({ queryKey: composerKey, exact: true })
                        context.client.setQueryData(composerKey, composerState)
                        const agentId =
                          composerState.binding?.binding_type === 'roster_agent'
                            ? composerState.binding.agent_id
                            : undefined
                        return invalidateQueryKeys(context.client, [
                          consoleQuery.agent.get.key(),
                          ...(agentId
                            ? [
                                consoleQuery.agent.byAgentId.get.queryKey({
                                  input: { params: { agent_id: agentId } },
                                }),
                              ]
                            : []),
                        ])
                      },
                    },
                  },
                },
              },
            },
          },
        },
      },
    },
    byResourceId: {
      apiKeys: {
        post: {
          mutationOptions: {
            // Writes the new key into its list, so the one-time secret shows at once.
            onSuccess: async (created, variables, _onMutateResult, context) => {
              const listKey = consoleQuery.apps.byResourceId.apiKeys.get.queryKey({
                input: { params: { resource_id: variables.params.resource_id } },
              })
              return addCreatedKeyToLists(context.client, listKey, created)
            },
          },
        },
        byApiKeyId: {
          delete: {
            mutationOptions: {
              // Waits for the API key list it deletes from.
              onSuccess: (_data, variables, _onMutateResult, context) =>
                invalidateQueryKeys(context.client, [
                  consoleQuery.apps.byResourceId.apiKeys.get.queryKey({
                    input: { params: { resource_id: variables.params.resource_id } },
                  }),
                ]),
            },
          },
        },
      },
    },
  }
}

// A comment's resolved state, on its thread and in its app's comment list. Reads running for
// the comment are stopped first, so none started before the write lands over it.
async function setCommentResolved(
  query: RouterUtils<ConsoleClient>,
  client: QueryClient,
  params: { app_id: string; comment_id: string },
  fields: { resolved: boolean; resolved_at?: number | null; resolved_by?: string | null },
) {
  const detailKey = query.apps.byAppId.workflow.comments.byCommentId.get.queryKey({
    input: { params },
  })
  const listKey = query.apps.byAppId.workflow.comments.get.queryKey({
    input: { params: { app_id: params.app_id } },
  })
  if (
    client.isFetching({ queryKey: detailKey, exact: true }) ||
    client.isFetching({ queryKey: listKey, exact: true })
  )
    await Promise.all([
      client.cancelQueries({ queryKey: detailKey, exact: true }),
      client.cancelQueries({ queryKey: listKey, exact: true }),
    ])
  client.setQueryData(detailKey, (detail) => (detail ? { ...detail, ...fields } : detail))
  client.setQueryData(listKey, (list) =>
    list
      ? {
          ...list,
          data: list.data.map((comment) =>
            comment.id === params.comment_id ? { ...comment, resolved: fields.resolved } : comment,
          ),
        }
      : list,
  )
}

// Writes the agents backed by an app; their detail is keyed by agent, not app. Agent detail
// reads are stopped first, so none started before the write lands over it.
async function updateAgentsOfApp(
  query: ConsoleQuery,
  client: QueryClient,
  appId: string,
  update: (agent: AgentAppDetailWithSite) => AgentAppDetailWithSite,
) {
  if (client.isFetching({ queryKey: query.agent.byAgentId.get.key() }))
    await client.cancelQueries({ queryKey: query.agent.byAgentId.get.key() })
  client.setQueriesData<AgentAppDetailWithSite>(
    { queryKey: query.agent.byAgentId.get.key() },
    (agent) => (agent?.app_id === appId ? update(agent) : agent),
  )
}

function annotationListKey(query: ConsoleQuery, appId: string) {
  return query.apps.byAppId.annotations.key({ input: { params: { app_id: appId } } })
}

class AppStarSnapshot {
  readonly sequence: number
  readonly appsQueries: Array<{ queryKey: QueryKey; previousIsStarred: boolean | undefined }>
  readonly appsInfiniteQueries: Array<{
    queryKey: QueryKey
    previousIsStarred: boolean | undefined
  }>
  readonly starredQueries: Array<{
    queryKey: QueryKey
    existed: boolean
    item?: AppPartial
    index: number
  }>

  constructor(
    sequence: number,
    appsQueries: Array<{ queryKey: QueryKey; previousIsStarred: boolean | undefined }>,
    appsInfiniteQueries: Array<{ queryKey: QueryKey; previousIsStarred: boolean | undefined }>,
    starredQueries: Array<{
      queryKey: QueryKey
      existed: boolean
      item?: AppPartial
      index: number
    }>,
  ) {
    this.sequence = sequence
    this.appsQueries = appsQueries
    this.appsInfiniteQueries = appsInfiniteQueries
    this.starredQueries = starredQueries
  }
}

function starQueryScopes(query: ConsoleQuery) {
  return {
    appsQueriesScope: { queryKey: query.apps.get.key({ type: 'query' }) },
    appsInfiniteScope: { queryKey: query.apps.get.key({ type: 'infinite' }) },
    starredScope: { queryKey: query.apps.starred.get.key({ type: 'query' }) },
  }
}

function appMatchesStarredQuery(queryKey: QueryKey, app: AppPartial): boolean {
  const options = queryKey[1] as { input?: { query?: GetAppsStarredData['query'] } } | undefined
  const query = options?.input?.query
  if (!query) return true
  if (query.mode && query.mode !== 'all' && app.mode !== query.mode) return false
  const keyword = query.name?.trim().toLowerCase()
  if (keyword && !app.name.toLowerCase().includes(keyword)) return false
  if (query.creator_ids?.length && app.created_by && !query.creator_ids.includes(app.created_by))
    return false
  if (query.tag_ids?.length && !app.tags?.some((tag) => query.tag_ids!.includes(tag.id)))
    return false
  return true
}

function updateAppStarFlagInPage(
  page: AppPagination,
  appId: string,
  isStarred: boolean | undefined,
): AppPagination {
  if (!page.data.some((item) => item.id === appId)) return page
  return {
    ...page,
    data: page.data.map((item) => (item.id === appId ? { ...item, is_starred: isStarred } : item)),
  }
}

function findAppInListCaches(
  appId: string,
  appsQueries: Array<[QueryKey, AppPagination | undefined]>,
  appsInfiniteQueries: Array<[QueryKey, InfiniteData<AppPagination, unknown> | undefined]>,
  starredQueries: Array<[QueryKey, AppPagination | undefined]>,
): AppPartial | undefined {
  for (const [, list] of appsInfiniteQueries) {
    for (const page of list?.pages ?? []) {
      const match = page.data.find((item) => item.id === appId)
      if (match) return match
    }
  }
  for (const [, list] of appsQueries) {
    const match = list?.data.find((item) => item.id === appId)
    if (match) return match
  }
  for (const [, list] of starredQueries) {
    const match = list?.data.find((item) => item.id === appId)
    if (match) return match
  }
  return undefined
}

async function applyAppStarOptimistically(
  query: ConsoleQuery,
  client: QueryClient,
  appId: string,
  nextStarred: boolean,
): Promise<AppStarSnapshot> {
  const { appsQueriesScope, appsInfiniteScope, starredScope } = starQueryScopes(query)
  const isFetchingPopulatedQuery = (candidate: { state: { data: unknown } }) =>
    candidate.state.data !== undefined
  if (
    client.isFetching({ ...appsQueriesScope, predicate: isFetchingPopulatedQuery }) ||
    client.isFetching({ ...appsInfiniteScope, predicate: isFetchingPopulatedQuery }) ||
    client.isFetching({ ...starredScope, predicate: isFetchingPopulatedQuery })
  ) {
    await Promise.all([
      client.cancelQueries({ ...appsQueriesScope, predicate: isFetchingPopulatedQuery }),
      client.cancelQueries({ ...appsInfiniteScope, predicate: isFetchingPopulatedQuery }),
      client.cancelQueries({ ...starredScope, predicate: isFetchingPopulatedQuery }),
    ])
  }

  const sequence = beginOptimisticSequence(client, `app-star:${appId}`)
  const appsQueries = client.getQueriesData<AppPagination>(appsQueriesScope)
  const appsInfiniteQueries =
    client.getQueriesData<InfiniteData<AppPagination, unknown>>(appsInfiniteScope)
  const starredQueries = client.getQueriesData<AppPagination>(starredScope)
  const targetApp = findAppInListCaches(appId, appsQueries, appsInfiniteQueries, starredQueries)

  const snapshot = new AppStarSnapshot(sequence, [], [], [])

  for (const [queryKey, list] of appsQueries) {
    const match = list?.data.find((item) => item.id === appId)
    if (!match) continue
    snapshot.appsQueries.push({ queryKey, previousIsStarred: match.is_starred })
    client.setQueriesData<AppPagination>(
      { queryKey, exact: true },
      (current) => current && updateAppStarFlagInPage(current, appId, nextStarred),
    )
  }

  for (const [queryKey, list] of appsInfiniteQueries) {
    const match = list?.pages.flatMap((page) => page.data).find((item) => item.id === appId)
    if (!match) continue
    snapshot.appsInfiniteQueries.push({ queryKey, previousIsStarred: match.is_starred })
    client.setQueriesData<InfiniteData<AppPagination, unknown>>(
      { queryKey, exact: true },
      (current) =>
        current && {
          ...current,
          pages: current.pages.map((page) => updateAppStarFlagInPage(page, appId, nextStarred)),
        },
    )
  }

  for (const [queryKey, list] of starredQueries) {
    if (!list) continue
    const index = list.data.findIndex((item) => item.id === appId)
    const existed = index !== -1
    if (!existed && (!nextStarred || !targetApp || !appMatchesStarredQuery(queryKey, targetApp)))
      continue
    snapshot.starredQueries.push({
      queryKey,
      existed,
      item: existed ? list.data[index] : undefined,
      index,
    })
    client.setQueriesData<AppPagination>({ queryKey, exact: true }, (current) => {
      if (!current) return current
      if (!nextStarred) {
        if (!current.data.some((item) => item.id === appId)) return current
        const total = Math.max(0, current.total - 1)
        return {
          ...current,
          data: current.data.filter((item) => item.id !== appId),
          total,
          has_more: current.page * current.limit < total,
        }
      }
      if (current.data.some((item) => item.id === appId))
        return updateAppStarFlagInPage(current, appId, true)
      if (!targetApp) return current
      const total = current.total + 1
      return {
        ...current,
        data: [{ ...targetApp, is_starred: true }, ...current.data],
        total,
        has_more: current.page * current.limit < total,
      }
    })
  }

  return snapshot
}

async function restoreAppStarSnapshot(
  client: QueryClient,
  appId: string,
  snapshot: AppStarSnapshot,
) {
  if (!isLatestOptimisticSequence(client, `app-star:${appId}`, snapshot.sequence)) return

  // Cancel only the queries captured in the snapshot so newer filter/search loads continue uninterrupted.
  const restoreKeys = [
    ...snapshot.appsQueries.map(({ queryKey }) => queryKey),
    ...snapshot.appsInfiniteQueries.map(({ queryKey }) => queryKey),
    ...snapshot.starredQueries.map(({ queryKey }) => queryKey),
  ]
  const fetchingKeys = restoreKeys.filter((queryKey) =>
    client.isFetching({ queryKey, exact: true }),
  )
  if (fetchingKeys.length > 0) {
    await Promise.all(
      fetchingKeys.map((queryKey) => client.cancelQueries({ queryKey, exact: true })),
    )
  }

  for (const { queryKey, previousIsStarred } of snapshot.appsQueries) {
    client.setQueriesData<AppPagination>(
      { queryKey, exact: true },
      (current) => current && updateAppStarFlagInPage(current, appId, previousIsStarred),
    )
  }

  for (const { queryKey, previousIsStarred } of snapshot.appsInfiniteQueries) {
    client.setQueriesData<InfiniteData<AppPagination, unknown>>(
      { queryKey, exact: true },
      (current) =>
        current && {
          ...current,
          pages: current.pages.map((page) =>
            updateAppStarFlagInPage(page, appId, previousIsStarred),
          ),
        },
    )
  }

  for (const entry of snapshot.starredQueries) {
    client.setQueriesData<AppPagination>({ queryKey: entry.queryKey, exact: true }, (current) => {
      if (!current) return current
      if (entry.existed && entry.item) {
        if (current.data.some((item) => item.id === appId)) {
          return {
            ...current,
            data: current.data.map((item) => (item.id === appId ? entry.item! : item)),
          }
        }
        const nextData = current.data.slice()
        nextData.splice(Math.min(entry.index, nextData.length), 0, entry.item)
        const total = current.total + 1
        return {
          ...current,
          data: nextData,
          total,
          has_more: current.page * current.limit < total,
        }
      }
      if (!current.data.some((item) => item.id === appId)) return current
      const total = Math.max(0, current.total - 1)
      return {
        ...current,
        data: current.data.filter((item) => item.id !== appId),
        total,
        has_more: current.page * current.limit < total,
      }
    })
  }
}

type AppStarPolicy = NonNullable<
  NonNullable<NonNullable<NonNullable<ConsolePolicies['apps']>['byAppId']>['star']>['post']
>

function starMutationPolicy(consoleQuery: ConsoleQuery, starred: boolean): AppStarPolicy {
  return {
    mutationOptions: {
      onMutate: ({ params }, context) =>
        applyAppStarOptimistically(consoleQuery, context.client, params.app_id, starred),
      onError: (_error, { params }, onMutateResult, context) => {
        if (!(onMutateResult instanceof AppStarSnapshot)) return
        return restoreAppStarSnapshot(context.client, params.app_id, onMutateResult)
      },
      onSuccess: (_data, { params }, onMutateResult, context) => {
        if (
          onMutateResult instanceof AppStarSnapshot &&
          !isLatestOptimisticSequence(
            context.client,
            `app-star:${params.app_id}`,
            onMutateResult.sequence,
          )
        )
          return
        return invalidateQueryKeys(context.client, [
          consoleQuery.apps.get.key(),
          consoleQuery.apps.starred.get.key(),
        ])
      },
    },
  }
}
