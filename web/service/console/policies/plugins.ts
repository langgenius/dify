import type { PluginInstallTaskStartResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { ConsoleQuery, WorkspaceCurrentPolicies } from './types'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { pluginTaskListInput, upsertStartedPluginTask } from '../plugin-task-cache'

// MCP edits and deletes report a refused write in the body as `result: 'error'`.
const isSuccessResult = (data: unknown) =>
  typeof data === 'object' && data !== null && 'result' in data && data.result === 'success'

// Model selectors list models by type, with their providers' status.
const modelTypeLists = 'workspaces.current.models.modelTypes'

const refreshesModelTypeLists = { mutationOptions: { meta: { alsoInvalidate: [modelTypeLists] } } }

// Tool pickers and the tools page list custom and workflow tools from the `tools` catalogs.
const customToolCatalog = 'workspaces.current.tools.api'
const workflowToolCatalog = 'workspaces.current.tools.workflow'

// Plugin lists show each plugin's endpoint counts.
const endpointCountReaders = [
  'workspaces.current.plugin.list.get',
  'workspaces.current.plugin.byCategory.list.get',
]

export function workspacePluginPolicies(
  consoleQuery: ConsoleQuery,
): Pick<
  WorkspaceCurrentPolicies,
  'modelProviders' | 'defaultModel' | 'toolProvider' | 'plugin' | 'endpoints'
> {
  const mcpListKeys = () => [
    consoleQuery.workspaces.current.toolProviders.get.key(),
    consoleQuery.workspaces.current.tools.mcp.get.key(),
  ]
  const refreshMCPLists = (client: QueryClient) => invalidateQueryKeys(client, mcpListKeys())

  return {
    // Credentials decide which models are available, so every write to them changes the
    // per-model-type lists. Switching or re-prioritizing also waits for the provider list.
    modelProviders: {
      byProvider: {
        preferredProviderType: {
          post: {
            mutationOptions: {
              meta: { alsoInvalidate: [modelTypeLists] },
              onSuccess: (_data, _variables, _result, { client }) =>
                invalidateQueryKeys(client, [
                  consoleQuery.workspaces.current.modelProviders.get.key(),
                ]),
            },
          },
        },
        credentials: {
          post: refreshesModelTypeLists,
          put: refreshesModelTypeLists,
          delete: refreshesModelTypeLists,
          switch: {
            post: {
              mutationOptions: {
                meta: { alsoInvalidate: [modelTypeLists] },
                onSuccess: (_data, _variables, _result, { client }) =>
                  invalidateQueryKeys(client, [
                    consoleQuery.workspaces.current.modelProviders.get.key(),
                  ]),
              },
            },
          },
        },
        models: {
          post: refreshesModelTypeLists,
          delete: refreshesModelTypeLists,
          enable: { patch: refreshesModelTypeLists },
          disable: { patch: refreshesModelTypeLists },
          order: {
            patch: {
              mutationOptions: {
                meta: { alsoInvalidate: [modelTypeLists] },
                onSuccess: (_data, variables, _result, { client }) =>
                  invalidateQueryKeys(client, [
                    consoleQuery.workspaces.current.modelProviders.byProvider.models.get.queryKey({
                      input: { params: { provider: variables.params.provider } },
                    }),
                  ]),
              },
            },
          },
          credentials: {
            post: refreshesModelTypeLists,
            put: refreshesModelTypeLists,
            delete: refreshesModelTypeLists,
            switch: { post: refreshesModelTypeLists },
          },
        },
      },
    },
    defaultModel: {
      post: {
        mutationOptions: {
          meta: { alsoInvalidate: [modelTypeLists] },
          // Waits for the saved model types' defaults.
          onSuccess: (response, { body }, _result, { client }) => {
            if (response.result !== 'success') return
            return invalidateQueryKeys(
              client,
              body.model_settings.map(({ model_type }) =>
                consoleQuery.workspaces.current.defaultModel.get.queryKey({
                  input: { query: { model_type } },
                }),
              ),
            )
          },
        },
      },
    },
    toolProvider: {
      api: {
        add: { post: { mutationOptions: { meta: { alsoInvalidate: [customToolCatalog] } } } },
        update: { post: { mutationOptions: { meta: { alsoInvalidate: [customToolCatalog] } } } },
        delete: { post: { mutationOptions: { meta: { alsoInvalidate: [customToolCatalog] } } } },
      },
      workflow: {
        create: { post: { mutationOptions: { meta: { alsoInvalidate: [workflowToolCatalog] } } } },
        update: { post: { mutationOptions: { meta: { alsoInvalidate: [workflowToolCatalog] } } } },
        delete: { post: { mutationOptions: { meta: { alsoInvalidate: [workflowToolCatalog] } } } },
      },
      // The MCP list opens the created or edited provider by its id, so writes wait for the
      // catalogs that list it. Edits and deletes report a refused write as `result: 'error'`.
      mcp: {
        post: {
          mutationOptions: { onSuccess: (_d, _v, _r, { client }) => refreshMCPLists(client) },
        },
        put: {
          mutationOptions: {
            onSuccess: (data, _v, _r, { client }) =>
              isSuccessResult(data) ? refreshMCPLists(client) : undefined,
          },
        },
        delete: {
          mutationOptions: {
            onSuccess: (data, _v, _r, { client }) =>
              isSuccessResult(data) ? refreshMCPLists(client) : undefined,
          },
        },
        update: {
          byProviderId: {
            get: {
              mutationOptions: {
                // Waits for the provider's tools and the lists that show its tools and status.
                onSuccess: (_data, { params }, _result, { client }) =>
                  invalidateQueryKeys(client, [
                    consoleQuery.workspaces.current.toolProvider.mcp.tools.byProviderId.get.queryKey(
                      { input: { params: { provider_id: params.provider_id } } },
                    ),
                    ...mcpListKeys(),
                  ]),
              },
            },
          },
        },
        auth: {
          post: {
            mutationOptions: {
              // A failed authorization can leave the provider disconnected.
              onError: (_error, _variables, _result, { client }) => {
                void refreshMCPLists(client)
              },
            },
          },
        },
      },
      builtin: {
        byProvider: {
          add: {
            post: {
              mutationOptions: {
                onSuccess: (_data, { params }, _result, { client }) =>
                  invalidateBuiltinCredentialQueries(consoleQuery, client, params.provider),
              },
            },
          },
          // The credential editor reopens with the values from these lists, so every
          // credential write waits for them; otherwise a quick reopen saves the old values back.
          update: {
            post: {
              mutationOptions: {
                onSuccess: (_data, { params }, _result, { client }) =>
                  invalidateBuiltinCredentialQueries(consoleQuery, client, params.provider),
              },
            },
          },
          oauth: {
            // Waits for the OAuth client settings it writes.
            customClient: {
              post: {
                mutationOptions: {
                  onSuccess: (_data, { params }, _result, { client }) =>
                    invalidateBuiltinOAuthClientQueries(consoleQuery, client, params.provider),
                },
              },
              delete: {
                mutationOptions: {
                  onSuccess: (_data, { params }, _result, { client }) =>
                    invalidateBuiltinOAuthClientQueries(consoleQuery, client, params.provider),
                },
              },
            },
          },
          defaultCredential: {
            post: {
              mutationOptions: {
                onSuccess: (_data, { params }, _result, { client }) =>
                  invalidateBuiltinCredentialQueries(consoleQuery, client, params.provider),
              },
            },
          },
          delete: {
            post: {
              mutationOptions: {
                onSuccess: (_data, { params }, _result, { client }) =>
                  invalidateBuiltinCredentialQueries(consoleQuery, client, params.provider),
              },
            },
          },
        },
      },
    },
    plugin: {
      readme: {
        get: {
          queryOptions: {
            meta: { errorToast: false },
            retry: false,
          },
        },
      },
      asset: {
        get: {
          // README images fall back to the URL in the markdown.
          queryOptions: { meta: { errorToast: false } },
        },
      },
      permission: {
        change: {
          post: {
            mutationOptions: {
              // Writes the accepted permission once saved; fallback invalidation refetches afterwards.
              onSuccess: async (_data, { body }, _result, { client }) => {
                const queryKey =
                  consoleQuery.workspaces.current.plugin.permission.fetch.get.queryKey()
                if (client.isFetching({ queryKey, exact: true }))
                  await client.cancelQueries({ queryKey, exact: true })
                client.setQueryData(queryKey, (previous) => {
                  const next = { ...previous, ...body }
                  if (next.install_permission === undefined || next.debug_permission === undefined)
                    return previous
                  return {
                    install_permission: next.install_permission,
                    debug_permission: next.debug_permission,
                  }
                })
              },
            },
          },
        },
      },
      autoUpgrade: {
        fetch: {
          get: {
            queryOptions: { staleTime: 60 * 1000 },
          },
        },
        change: {
          post: {
            mutationOptions: {
              onSuccess: async (_data, { body }, _result, { client }) => {
                const queryKey =
                  consoleQuery.workspaces.current.plugin.autoUpgrade.fetch.get.queryKey({
                    input: { query: { category: body.category } },
                  })
                if (client.isFetching({ queryKey, exact: true }))
                  await client.cancelQueries({ queryKey, exact: true })
                client.setQueryData(queryKey, (previous) => {
                  const merged = { ...previous?.auto_upgrade, ...body.auto_upgrade }
                  if (
                    merged.strategy_setting === undefined ||
                    merged.upgrade_mode === undefined ||
                    merged.upgrade_time_of_day === undefined ||
                    merged.exclude_plugins === undefined ||
                    merged.include_plugins === undefined
                  )
                    return previous
                  return {
                    category: body.category,
                    auto_upgrade: {
                      strategy_setting: merged.strategy_setting,
                      upgrade_mode: merged.upgrade_mode,
                      upgrade_time_of_day: merged.upgrade_time_of_day,
                      exclude_plugins: merged.exclude_plugins,
                      include_plugins: merged.include_plugins,
                    },
                  }
                })
              },
            },
          },
        },
        exclude: {
          post: {
            mutationOptions: {
              // Waits for the category's auto-upgrade settings.
              onSettled: (_data, error, variables, _result, context) => {
                if (error) return
                return invalidateQueryKeys(context.client, [
                  consoleQuery.workspaces.current.plugin.autoUpgrade.fetch.get.queryKey({
                    input: { query: { category: variables.body.category } },
                  }),
                ])
              },
            },
          },
        },
      },
      upload: {
        github: {
          post: {
            // Stages a GitHub plugin before installation begins; no workspace plugin cache changes yet.
            mutationOptions: { meta: { invalidate: false } },
          },
        },
      },
      tasks: {
        byTaskId: {
          delete: {
            byIdentifier: {
              post: {
                mutationOptions: {
                  onSuccess: (_data, _variables, _result, { client }) =>
                    invalidateQueryKeys(client, [pluginTaskListKey(consoleQuery)], { exact: true }),
                },
              },
            },
          },
        },
      },
      install: {
        marketplace: {
          post: {
            mutationOptions: {
              onSuccess: (response, _variables, _result, { client }) => {
                // Queued installs refresh on task completion. Immediate installs have no
                // completion event; refresh tool discovery alongside the plugin domain.
                if (response.all_installed)
                  void invalidateQueryKeys(client, [
                    consoleQuery.workspaces.current.tools.builtin.get.queryKey(),
                    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.tools.get.key(),
                    consoleQuery.workspaces.current.toolProviders.get.key(),
                    consoleQuery.rag.pipelines.recommendedPlugins.get.queryKey({
                      input: { query: { type: 'tool' } },
                    }),
                  ])
                return recordStartedPluginTask(consoleQuery, client, response)
              },
            },
          },
        },
        pkg: {
          post: {
            mutationOptions: {
              onSuccess: (response, _variables, _result, context) =>
                recordStartedPluginTask(consoleQuery, context.client, response),
            },
          },
        },
        github: {
          post: {
            mutationOptions: {
              onSuccess: (response, _variables, _result, context) =>
                recordStartedPluginTask(consoleQuery, context.client, response),
            },
          },
        },
      },
      upgrade: {
        marketplace: {
          post: {
            mutationOptions: {
              onSuccess: (response, _variables, _result, context) =>
                recordStartedPluginTask(consoleQuery, context.client, response),
            },
          },
        },
      },
    },
    // Endpoint writes change the endpoint list and the endpoint counts shown on plugin lists.
    // Each waits for the endpoint list, also after a failure.
    endpoints: {
      post: {
        mutationOptions: {
          meta: { alsoInvalidate: endpointCountReaders },
          onSettled: (_data, error, _variables, _result, { client }) =>
            invalidateEndpointQueries(consoleQuery, client, error),
        },
      },
      byId: {
        patch: {
          mutationOptions: {
            meta: { alsoInvalidate: endpointCountReaders },
            onSettled: (_data, error, _variables, _result, { client }) =>
              invalidateEndpointQueries(consoleQuery, client, error),
          },
        },
        delete: {
          mutationOptions: {
            meta: { alsoInvalidate: endpointCountReaders },
            onSettled: (_data, error, _variables, _result, { client }) =>
              invalidateEndpointQueries(consoleQuery, client, error),
          },
        },
      },
      enable: {
        post: {
          mutationOptions: {
            meta: { alsoInvalidate: endpointCountReaders },
            // The endpoint switch reads the refreshed list and stays disabled until it lands.
            onSettled: (_data, error, _variables, _result, { client }) =>
              invalidateEndpointQueries(consoleQuery, client, error),
          },
        },
      },
      disable: {
        post: {
          mutationOptions: {
            meta: { alsoInvalidate: endpointCountReaders },
            // The endpoint switch reads the refreshed list and stays disabled until it lands.
            onSettled: (_data, error, _variables, _result, { client }) =>
              invalidateEndpointQueries(consoleQuery, client, error),
          },
        },
      },
    },
  }
}

// Returns once the endpoint list has refreshed. The fallback refreshes plugin counts after a
// success; after a failure they refresh here.
function invalidateEndpointQueries(query: ConsoleQuery, client: QueryClient, error: unknown) {
  if (error)
    void invalidateQueryKeys(client, [
      query.workspaces.current.plugin.list.get.key(),
      query.workspaces.current.plugin.byCategory.list.get.key(),
    ])
  return invalidateQueryKeys(client, [query.workspaces.current.endpoints.list.key()])
}

function invalidateBuiltinCredentialQueries(
  query: ConsoleQuery,
  client: QueryClient,
  provider: string,
) {
  const input = { input: { params: { provider } } }
  const builtin = query.workspaces.current.toolProvider.builtin.byProvider
  return invalidateQueryKeys(client, [
    builtin.credential.info.get.key(input),
    builtin.credentials.get.key(input),
    query.workspaces.current.tools.builtin.get.key(),
  ])
}

function invalidateBuiltinOAuthClientQueries(
  query: ConsoleQuery,
  client: QueryClient,
  provider: string,
) {
  const input = { input: { params: { provider } } }
  const oauth = query.workspaces.current.toolProvider.builtin.byProvider.oauth
  return invalidateQueryKeys(client, [
    oauth.clientSchema.get.key(input),
    oauth.customClient.get.key(input),
  ])
}

// The task list a started install or upgrade is written into.
function pluginTaskListKey(query: ConsoleQuery) {
  return query.workspaces.current.plugin.tasks.get.queryKey({ input: pluginTaskListInput })
}

async function recordStartedPluginTask(
  query: ConsoleQuery,
  client: QueryClient,
  response: PluginInstallTaskStartResponse,
) {
  if (response.task) {
    const queryKey = pluginTaskListKey(query)
    if (client.isFetching({ queryKey, exact: true }))
      await client.cancelQueries({ queryKey, exact: true })
  }
  upsertStartedPluginTask(query, client, response)
}
