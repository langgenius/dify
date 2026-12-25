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
import { hashKey } from '@tanstack/react-query'
import { isWorkflowAppMode } from '@/app/components/apps/app-type'
import {
  markAppDeletionFailed,
  markAppDeletionStarted,
  markAppDeletionSucceeded,
} from '@/service/app-deletion'
import { getHttpErrorStatus } from '@/service/http-error'
import {
  beginOptimisticSequence,
  notifyOptimisticSequence,
  resolveRestoredListIndex,
} from '@/service/optimistic-sequence'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import {
  syncAppWorkflowVersionCaches,
  syncWorkflowDeploymentCaches,
} from '../workflow-version-cache'
import { addCreatedKeyToLists, logExportMutationPolicies } from './shared'

// Readers of an app's published workflow outside the apps domain: evaluation metrics and
// workflow pickers, roster agents that reference the workflow, multi-environment deployments, and
// trigger subscriptions, which count the published workflows that use them.
const publishedWorkflowReaders = [
  'byEvaluateTargetType',
  'workspaces.current.availableEvaluationWorkflows',
  'agent',
  'enterprise.appDeploy',
  'workspaces.current.triggerProvider.byProvider.subscriptions.list',
]

function appLogExportPolicies(
  consoleQuery: ConsoleQuery,
  resource: 'conversationLogExports' | 'workflowLogExports',
) {
  return logExportMutationPolicies<{ app_id: string }>(
    consoleQuery,
    ({ app_id }) =>
      consoleQuery.apps.byAppId[resource].latest.get.queryKey({ input: { params: { app_id } } }),
    (params) => consoleQuery.apps.byAppId[resource].byTaskId.get.queryKey({ input: { params } }),
  )
}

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
      webappAccess: {
        put: {
          mutationOptions: {
            // The access dialog reopens with the access mode and subjects from these queries
            // (the app or agent detail shows the mode), and the access point shows whether the
            // current user can still open the app, so the save waits for them.
            onSuccess: (_data, _variables, _result, context) =>
              invalidateQueryKeys(context.client, [
                consoleQuery.enterprise.webAppAuth.getWebAppAccessMode.key(),
                consoleQuery.apps.byAppId.webappAccess.subjects.get.key(),
                consoleQuery.enterprise.webAppAuth.isUserAllowedToAccessWebApp.key(),
                consoleQuery.apps.byAppId.get.key(),
                consoleQuery.agent.byAgentId.get.key(),
              ]),
          },
        },
      },
      conversationLogExports: appLogExportPolicies(consoleQuery, 'conversationLogExports'),
      workflowLogExports: appLogExportPolicies(consoleQuery, 'workflowLogExports'),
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
          // An available App can hand its slot to a disabled native Agent.
          meta: {
            alsoInvalidate: [
              'features',
              'workspaces.current.logExports',
              'billing.appRetentionAdjustment.get',
              'agent.get',
              'agent.byAgentId.get',
              'agent.inviteOptions.get',
              'workspaces.current.tools.workflow.get',
            ],
          },
          onMutate: ({ params }) => markAppDeletionStarted(params.app_id),
          onError: (_error, { params }) => markAppDeletionFailed(params.app_id),
          onSuccess: (_data, { params }, _onMutateResult, context) => {
            markAppDeletionSucceeded(params.app_id)
            markAppDeletedInStarLedger(context.client, params.app_id)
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
            meta: { alsoInvalidate: ['features'] },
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
                callAgents: {
                  references: {
                    get: { queryOptions: { staleTime: 0 } },
                  },
                },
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
                    onSettled: (_data, error, { params }, _result, { client }) => {
                      const draft = consoleQuery.apps.byAppId.workflows.draft
                      // A lost response may follow a saved write. Always recheck publication.
                      const keys: QueryKey[] = [
                        draft.callAgentChecklist.get.queryKey({
                          input: { params: { app_id: params.app_id } },
                        }),
                      ]
                      if (!error || getHttpErrorStatus(error) === 409)
                        keys.push(
                          draft.nodes.byNodeId.agentComposer.callAgents.references.get.queryKey({
                            input: { params },
                          }),
                        )
                      void invalidateQueryKeys(client, keys, { exact: true })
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
                      meta: { alsoInvalidate: ['agent', 'features'] },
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

class AppStarMutationToken {
  readonly mutationId: number
  readonly appId: string

  constructor(mutationId: number, appId: string) {
    this.mutationId = mutationId
    this.appId = appId
  }
}

type PendingAppStarAction = {
  id: number
  starred: boolean
  status: 'pending' | 'succeeded'
}

type AppStarListBaseline = {
  queryKey: QueryKey
  previousIsStarred: boolean | undefined
}

type AppStarStarredBaseline = {
  queryKey: QueryKey
  existed: boolean
  item?: AppPartial
  index: number
}

type AppStarLedgerEntry = {
  appsQueries: Map<string, AppStarListBaseline>
  appsInfiniteQueries: Map<string, AppStarListBaseline>
  starredQueries: Map<string, AppStarStarredBaseline>
  stopTrackingReads: () => void
  lastSyncedApps: Map<string, AppPartial>
  appSnapshot?: AppPartial
  deleted: boolean
  actions: PendingAppStarAction[]
}

type AppStarLedger = {
  apps: Map<string, AppStarLedgerEntry>
  starredOrderBaselines: Map<string, string[]>
  activeMutationIds: Set<number>
  needsInvalidation: boolean
  queriesToRefresh: Map<string, QueryKey>
}

const appStarLedgers = new WeakMap<QueryClient, AppStarLedger>()
let nextAppStarMutationId = 0

function getAppStarLedger(client: QueryClient): AppStarLedger {
  let ledger = appStarLedgers.get(client)
  if (!ledger) {
    ledger = {
      apps: new Map(),
      starredOrderBaselines: new Map(),
      activeMutationIds: new Set(),
      needsInvalidation: false,
      queriesToRefresh: new Map(),
    }
    appStarLedgers.set(client, ledger)
  }
  return ledger
}

function markAppDeletedInStarLedger(client: QueryClient, appId: string) {
  const entry = appStarLedgers.get(client)?.apps.get(appId)
  if (entry) entry.deleted = true
}

/** Returns the shared optimistic sequence key for an app's star state. */
export function getAppStarSequenceKey(appId: string): string {
  return `app-star:${appId}`
}

/** Returns the latest projected star state from the shared ledger while star mutations are active. */
export function getOptimisticAppStarred(client: QueryClient, appId: string): boolean | undefined {
  const entry = appStarLedgers.get(client)?.apps.get(appId)
  if (!entry || entry.deleted) return undefined
  return entry.actions.at(-1)?.starred
}

function starQueryScopes(query: ConsoleQuery) {
  return {
    appsQueriesScope: { queryKey: query.apps.get.key({ type: 'query' }) },
    appsInfiniteScope: { queryKey: query.apps.get.key({ type: 'infinite' }) },
    starredScope: { queryKey: query.apps.starred.get.key({ type: 'query' }) },
  }
}

function getStarredQueryFilters(queryKey: QueryKey) {
  const options = queryKey[1] as { input?: { query?: GetAppsStarredData['query'] } } | undefined
  return options?.input?.query
}

// The API accepts compact, braced and URN forms and returns canonical UUIDs.
function uuidDigits(id: string): string {
  return id
    .trim()
    .replace(/^urn:uuid:/, '')
    .replace(/^\{|\}$/g, '')
    .replaceAll('-', '')
    .toLowerCase()
}

function appMatchesStarredQuery(query: GetAppsStarredData['query'], app: AppPartial): boolean {
  if (!query) return true
  if (query.mode && query.mode !== 'all' && app.mode !== query.mode) return false
  if (
    query.published !== undefined &&
    (!isWorkflowAppMode(app.mode) || Boolean(app.workflow) !== query.published)
  )
    return false
  if (query.name) {
    // The Studio API matches the first 30 Unicode code points of the search term.
    const keyword = Array.from(query.name).slice(0, 30).join('').toLowerCase()
    if (!app.name.toLowerCase().includes(keyword)) return false
  }
  if (query.creator_ids?.length && app.created_by) {
    const creator = uuidDigits(app.created_by)
    if (!query.creator_ids.some((id) => uuidDigits(id) === creator)) return false
  }
  if (query.tag_ids?.length) {
    const appTagIds = new Set(app.tags?.map((tag) => uuidDigits(tag.id)))
    if (!query.tag_ids.every((id) => appTagIds.has(uuidDigits(id)))) return false
  }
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

async function cancelAndTrackStarQueries(
  client: QueryClient,
  ledger: AppStarLedger,
  queryKeys: Iterable<QueryKey>,
) {
  const seenHashes = new Set<string>()
  const fetchingKeys: QueryKey[] = []
  for (const queryKey of queryKeys) {
    const queryHash = hashKey(queryKey)
    if (seenHashes.has(queryHash)) continue
    seenHashes.add(queryHash)
    if (!client.isFetching({ queryKey, exact: true })) continue
    ledger.queriesToRefresh.set(queryHash, queryKey)
    fetchingKeys.push(queryKey)
  }
  if (fetchingKeys.length > 0) {
    await Promise.all(
      fetchingKeys.map((queryKey) => client.cancelQueries({ queryKey, exact: true })),
    )
  }
}

async function cancelFetchingStarQueries(
  query: ConsoleQuery,
  client: QueryClient,
  ledger: AppStarLedger,
) {
  const { appsQueriesScope, appsInfiniteScope, starredScope } = starQueryScopes(query)
  const cache = client.getQueryCache()
  const populatedFetchingKeys: QueryKey[] = []
  for (const scope of [appsQueriesScope, appsInfiniteScope, starredScope]) {
    const queries = cache.findAll({
      ...scope,
      fetchStatus: 'fetching',
      predicate: (candidate) => candidate.state.data !== undefined,
    })
    for (const candidate of queries) populatedFetchingKeys.push(candidate.queryKey)
  }
  await cancelAndTrackStarQueries(client, ledger, populatedFetchingKeys)
}

async function cancelCapturedStarQueries(
  client: QueryClient,
  ledger: AppStarLedger,
  entry: AppStarLedgerEntry,
) {
  // Cancel only the queries captured in the ledger so newer filter/search loads continue uninterrupted.
  const capturedKeys = [
    ...entry.appsQueries.values(),
    ...entry.appsInfiniteQueries.values(),
    ...entry.starredQueries.values(),
  ].map(({ queryKey }) => queryKey)
  await cancelAndTrackStarQueries(client, ledger, capturedKeys)
}

function flushPendingStarInvalidation(
  query: ConsoleQuery,
  client: QueryClient,
  ledger: AppStarLedger,
) {
  if (ledger.needsInvalidation) {
    ledger.needsInvalidation = false
    ledger.queriesToRefresh.clear()
    return invalidateQueryKeys(client, [query.apps.get.key(), query.apps.starred.get.key()])
  }
  if (ledger.queriesToRefresh.size > 0) {
    const keys = Array.from(ledger.queriesToRefresh.values())
    ledger.queriesToRefresh.clear()
    return invalidateQueryKeys(client, keys, { exact: true })
  }
}

function foldAppStarActionIntoBaselines(
  ledger: AppStarLedger,
  appId: string,
  entry: AppStarLedgerEntry,
  starred: boolean,
) {
  for (const baseline of entry.appsQueries.values()) baseline.previousIsStarred = starred
  for (const baseline of entry.appsInfiniteQueries.values()) baseline.previousIsStarred = starred
  for (const [queryHash, baseline] of entry.starredQueries.entries()) {
    const baselineOrder = ledger.starredOrderBaselines.get(queryHash)
    if (
      starred &&
      (!entry.appSnapshot ||
        appMatchesStarredQuery(getStarredQueryFilters(baseline.queryKey), entry.appSnapshot))
    ) {
      if (!baseline.existed) {
        baseline.existed = true
        baseline.item = entry.appSnapshot ? { ...entry.appSnapshot, is_starred: true } : undefined
        baseline.index = 0
      } else if (baseline.item) {
        baseline.item = { ...baseline.item, is_starred: true }
      }
      if (baselineOrder && !baselineOrder.includes(appId)) baselineOrder.unshift(appId)
    } else {
      baseline.existed = false
      baseline.item = undefined
      baseline.index = -1
      if (baselineOrder) {
        ledger.starredOrderBaselines.set(
          queryHash,
          baselineOrder.filter((id) => id !== appId),
        )
      }
    }
  }
}

function getLatestCachedApp(
  query: ConsoleQuery,
  client: QueryClient,
  entry: AppStarLedgerEntry,
  appId: string,
): AppPartial | undefined {
  const { appsQueriesScope, appsInfiniteScope, starredScope } = starQueryScopes(query)
  let latest = entry.appSnapshot
  let latestReadAt = -1
  const consider = (queryKey: QueryKey, item: AppPartial | undefined) => {
    // Reuse the app snapshot until a list supplies new metadata.
    if (!item || entry.lastSyncedApps.get(hashKey(queryKey)) === item) return
    const readAt = client.getQueryState(queryKey)?.dataUpdatedAt ?? 0
    if (
      item.updated_at != null &&
      latest?.updated_at != null &&
      item.updated_at !== latest.updated_at
    ) {
      if (item.updated_at < latest.updated_at) return
    } else if (readAt <= latestReadAt) return
    latest = item
    latestReadAt = readAt
  }

  for (const [queryKey, list] of client.getQueriesData<AppPagination>(starredScope))
    consider(
      queryKey,
      list?.data.find((item) => item.id === appId),
    )

  for (const [queryKey, list] of client.getQueriesData<InfiniteData<AppPagination, unknown>>(
    appsInfiniteScope,
  )) {
    const match = list?.pages.flatMap((page) => page.data).find((item) => item.id === appId)
    consider(queryKey, match)
  }

  for (const [queryKey, list] of client.getQueriesData<AppPagination>(appsQueriesScope))
    consider(
      queryKey,
      list?.data.find((item) => item.id === appId),
    )

  return latest
}

function recordSyncedAppReferences(
  query: ConsoleQuery,
  client: QueryClient,
  entry: AppStarLedgerEntry,
  appId: string,
) {
  const { appsQueriesScope, appsInfiniteScope, starredScope } = starQueryScopes(query)
  const recordList = (
    queryKey: QueryKey,
    items: readonly AppPartial[] | undefined,
    tracked: boolean,
  ) => {
    if (!tracked) return
    const queryHash = hashKey(queryKey)
    const match = items?.find((item) => item.id === appId)
    if (match) entry.lastSyncedApps.set(queryHash, match)
    else entry.lastSyncedApps.delete(queryHash)
  }

  for (const [queryKey, list] of client.getQueriesData<AppPagination>(appsQueriesScope))
    recordList(queryKey, list?.data, entry.appsQueries.has(hashKey(queryKey)))

  for (const [queryKey, list] of client.getQueriesData<InfiniteData<AppPagination, unknown>>(
    appsInfiniteScope,
  )) {
    recordList(
      queryKey,
      list?.pages.flatMap((page) => page.data),
      entry.appsInfiniteQueries.has(hashKey(queryKey)),
    )
  }

  for (const [queryKey, list] of client.getQueriesData<AppPagination>(starredScope))
    recordList(queryKey, list?.data, entry.starredQueries.has(hashKey(queryKey)))
}

function syncAppStarCaches(
  query: ConsoleQuery,
  client: QueryClient,
  appId: string,
  ledger: AppStarLedger,
  entry: AppStarLedgerEntry,
) {
  // Callers cancel running reads for these keys before syncing.
  const hasPendingActions = entry.actions.length > 0
  const projectedActionStarred = hasPendingActions ? entry.actions.at(-1)!.starred : undefined
  // Changing a star must preserve when the list last received its app metadata.
  for (const { queryKey, previousIsStarred } of entry.appsQueries.values()) {
    const targetIsStarred = projectedActionStarred ?? previousIsStarred
    client.setQueriesData<AppPagination>(
      { queryKey, exact: true },
      (current) => current && updateAppStarFlagInPage(current, appId, targetIsStarred),
      { updatedAt: client.getQueryState(queryKey)?.dataUpdatedAt },
    )
  }

  for (const { queryKey, previousIsStarred } of entry.appsInfiniteQueries.values()) {
    const targetIsStarred = projectedActionStarred ?? previousIsStarred
    client.setQueriesData<InfiniteData<AppPagination, unknown>>(
      { queryKey, exact: true },
      (current) =>
        current && {
          ...current,
          pages: current.pages.map((page) => updateAppStarFlagInPage(page, appId, targetIsStarred)),
        },
      { updatedAt: client.getQueryState(queryKey)?.dataUpdatedAt },
    )
  }

  for (const [queryHash, baseline] of entry.starredQueries.entries()) {
    const sourceItem = entry.appSnapshot ?? baseline.item
    const targetIsStarred =
      (projectedActionStarred ?? baseline.existed) &&
      (!sourceItem || appMatchesStarredQuery(getStarredQueryFilters(baseline.queryKey), sourceItem))
    const baselineOrder = ledger.starredOrderBaselines.get(queryHash)
    client.setQueriesData<AppPagination>(
      { queryKey: baseline.queryKey, exact: true },
      (current) => {
        if (!current) return current
        if (!targetIsStarred) {
          if (!current.data.some((item) => item.id === appId)) return current
          const total = Math.max(0, current.total - 1)
          return {
            ...current,
            data: current.data.filter((item) => item.id !== appId),
            total,
            has_more: current.page * current.limit < total,
          }
        }
        if (current.data.some((item) => item.id === appId)) {
          if (!sourceItem) return updateAppStarFlagInPage(current, appId, true)
          return {
            ...current,
            data: current.data.map((item) =>
              item.id === appId ? { ...item, ...sourceItem, is_starred: true } : item,
            ),
          }
        }
        if (!sourceItem) return current
        const restoredItem = { ...sourceItem, is_starred: true }
        if (baseline.existed && baseline.item) {
          const restoreIndex = resolveRestoredListIndex(
            current.data.map((item) => item.id),
            appId,
            baselineOrder,
            baseline.index,
            'start',
          )
          const nextData = current.data.slice()
          nextData.splice(restoreIndex, 0, restoredItem)
          const total = current.total + 1
          return {
            ...current,
            data: nextData,
            total,
            has_more: current.page * current.limit < total,
          }
        }
        const total = current.total + 1
        return {
          ...current,
          data: [restoredItem, ...current.data],
          total,
          has_more: current.page * current.limit < total,
        }
      },
      { updatedAt: client.getQueryState(baseline.queryKey)?.dataUpdatedAt },
    )
  }

  recordSyncedAppReferences(query, client, entry, appId)
}

async function applyAppStarOptimistically(
  query: ConsoleQuery,
  client: QueryClient,
  appId: string,
  nextStarred: boolean,
): Promise<AppStarMutationToken> {
  beginOptimisticSequence(client, getAppStarSequenceKey(appId))
  const mutationId = ++nextAppStarMutationId
  const ledger = getAppStarLedger(client)
  ledger.activeMutationIds.add(mutationId)

  try {
    await cancelFetchingStarQueries(query, client, ledger)
  } catch (error) {
    ledger.activeMutationIds.delete(mutationId)
    if (ledger.activeMutationIds.size === 0) {
      ledger.starredOrderBaselines.clear()
      const flush = flushPendingStarInvalidation(query, client, ledger)
      if (flush) await flush.catch(() => undefined)
    }
    throw error
  }

  const { appsQueriesScope, appsInfiniteScope, starredScope } = starQueryScopes(query)
  const appsQueries = client.getQueriesData<AppPagination>(appsQueriesScope)
  const appsInfiniteQueries =
    client.getQueriesData<InfiniteData<AppPagination, unknown>>(appsInfiniteScope)
  const starredQueries = client.getQueriesData<AppPagination>(starredScope)

  let entry = ledger.apps.get(appId)
  if (!entry) {
    const baselines = new Map<string, AppStarStarredBaseline>()
    entry = {
      appsQueries: new Map(),
      appsInfiniteQueries: new Map(),
      starredQueries: baselines,
      stopTrackingReads: client.getQueryCache().subscribe((event) => {
        if (event.type !== 'updated' || event.action.type !== 'success' || event.action.manual)
          return
        const baseline = baselines.get(event.query.queryHash)
        if (baseline && getStarredQueryFilters(baseline.queryKey)?.published !== undefined) {
          const page = event.action.data as AppPagination
          // A collaborator's publish can change which favorites list should restore this app.
          baseline.index = page.data.findIndex((item) => item.id === appId)
          baseline.item = page.data[baseline.index]
          baseline.existed = baseline.index !== -1
        }
      }),
      lastSyncedApps: new Map(),
      deleted: false,
      actions: [],
    }
    ledger.apps.set(appId, entry)
  }

  const targetApp = getLatestCachedApp(query, client, entry, appId)
  entry.appSnapshot = targetApp

  if (!entry.deleted) {
    for (const [queryKey, list] of appsQueries) {
      const queryHash = hashKey(queryKey)
      if (entry.appsQueries.has(queryHash)) continue
      const match = list?.data.find((item) => item.id === appId)
      if (!match) continue
      entry.appsQueries.set(queryHash, { queryKey, previousIsStarred: match.is_starred })
    }

    for (const [queryKey, list] of appsInfiniteQueries) {
      const queryHash = hashKey(queryKey)
      if (entry.appsInfiniteQueries.has(queryHash)) continue
      const match = list?.pages.flatMap((page) => page.data).find((item) => item.id === appId)
      if (!match) continue
      entry.appsInfiniteQueries.set(queryHash, { queryKey, previousIsStarred: match.is_starred })
    }

    for (const [queryKey, list] of starredQueries) {
      if (!list) continue
      const queryHash = hashKey(queryKey)
      if (!ledger.starredOrderBaselines.has(queryHash)) {
        ledger.starredOrderBaselines.set(
          queryHash,
          list.data.map((item) => item.id),
        )
      }
      if (entry.starredQueries.has(queryHash)) continue
      const index = list.data.findIndex((item) => item.id === appId)
      const existed = index !== -1
      if (
        !existed &&
        (!nextStarred ||
          !targetApp ||
          !appMatchesStarredQuery(getStarredQueryFilters(queryKey), targetApp))
      )
        continue
      entry.starredQueries.set(queryHash, {
        queryKey,
        existed,
        item: existed ? list.data[index] : undefined,
        index,
      })
    }
  }

  entry.actions.push({ id: mutationId, starred: nextStarred, status: 'pending' })
  if (!entry.deleted) syncAppStarCaches(query, client, appId, ledger, entry)
  notifyOptimisticSequence(client, getAppStarSequenceKey(appId))

  return new AppStarMutationToken(mutationId, appId)
}

async function settleAppStarMutation(
  query: ConsoleQuery,
  client: QueryClient,
  token: AppStarMutationToken,
  outcome: 'success' | 'error',
) {
  const ledger = appStarLedgers.get(client)
  if (!ledger) {
    if (outcome === 'success')
      return invalidateQueryKeys(client, [query.apps.get.key(), query.apps.starred.get.key()])
    return
  }

  const preEntry = ledger.apps.get(token.appId)
  const preActionIndex = preEntry?.actions.findIndex((item) => item.id === token.mutationId) ?? -1
  if (preEntry && !preEntry.deleted && preActionIndex !== -1) {
    const syncNeeded = outcome === 'error' || preEntry.actions.length > 1
    if (syncNeeded) await cancelCapturedStarQueries(client, ledger, preEntry)
  }

  const entry = ledger.apps.get(token.appId)
  const actionIndex = entry?.actions.findIndex((item) => item.id === token.mutationId) ?? -1
  if (entry && actionIndex !== -1) {
    const syncNeeded = !entry.deleted && (outcome === 'error' || entry.actions.length > 1)
    if (syncNeeded) entry.appSnapshot = getLatestCachedApp(query, client, entry, token.appId)
    if (outcome === 'error') {
      entry.actions.splice(actionIndex, 1)
      if (entry.appSnapshot && isWorkflowAppMode(entry.appSnapshot.mode)) {
        const { starredScope } = starQueryScopes(query)
        for (const cached of client.getQueryCache().findAll(starredScope)) {
          const filters = getStarredQueryFilters(cached.queryKey)
          // A collaborator may have published the app while the write was pending.
          if (
            filters?.published !== undefined &&
            (entry.starredQueries.has(cached.queryHash) ||
              appMatchesStarredQuery({ ...filters, published: undefined }, entry.appSnapshot))
          )
            ledger.queriesToRefresh.set(cached.queryHash, cached.queryKey)
        }
      }
    } else {
      entry.actions[actionIndex]!.status = 'succeeded'
      ledger.needsInvalidation = true
    }

    while (entry.actions[0]?.status === 'succeeded') {
      const done = entry.actions.shift()!
      foldAppStarActionIntoBaselines(ledger, token.appId, entry, done.starred)
    }

    if (syncNeeded) syncAppStarCaches(query, client, token.appId, ledger, entry)

    if (entry.actions.length === 0) {
      entry.stopTrackingReads()
      ledger.apps.delete(token.appId)
    }
    notifyOptimisticSequence(client, getAppStarSequenceKey(token.appId))
  }

  ledger.activeMutationIds.delete(token.mutationId)
  if (ledger.activeMutationIds.size === 0) {
    ledger.starredOrderBaselines.clear()
    return flushPendingStarInvalidation(query, client, ledger)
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
      onError: (_error, _variables, onMutateResult, context) => {
        if (!(onMutateResult instanceof AppStarMutationToken)) return
        return settleAppStarMutation(consoleQuery, context.client, onMutateResult, 'error')
      },
      onSuccess: (_data, _variables, onMutateResult, context) => {
        if (!(onMutateResult instanceof AppStarMutationToken)) {
          const ledger = appStarLedgers.get(context.client)
          if (ledger && ledger.activeMutationIds.size > 0) {
            ledger.needsInvalidation = true
            return
          }
          if (ledger) {
            ledger.needsInvalidation = false
            ledger.queriesToRefresh.clear()
          }
          return invalidateQueryKeys(context.client, [
            consoleQuery.apps.get.key(),
            consoleQuery.apps.starred.get.key(),
          ])
        }
        return settleAppStarMutation(consoleQuery, context.client, onMutateResult, 'success')
      },
    },
  }
}
