import type { BuiltInSuspension } from '@dify/contracts/enterprise-app-deploy/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { ConsolePolicies, ConsoleQuery } from './types'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { addCreatedKeyToLists } from './shared'

export function enterprisePolicies(consoleQuery: ConsoleQuery): ConsolePolicies['enterprise'] {
  const deploymentKeys = ({
    app_id,
    environment_id,
  }: {
    app_id: string
    environment_id: string
  }) => {
    const deployments = consoleQuery.enterprise.appDeploy.deploymentService
    return [
      deployments.listEnvironmentDeployments.queryKey({ input: { params: { app_id } } }),
      deployments.getEnvironmentDeployment.queryKey({
        input: { params: { app_id, environment_id } },
      }),
    ]
  }
  const mcpServerKey = ({ app_id, environment_id }: { app_id: string; environment_id: string }) =>
    consoleQuery.enterprise.appDeploy.accessService.getEnvironmentMcpServer.queryOptions({
      input: { params: { app_id, environment_id } },
    }).queryKey
  const syncBuiltInSuspension = async (
    client: QueryClient,
    app_id: string,
    suspension: BuiltInSuspension,
  ) => {
    const deployments = consoleQuery.enterprise.appDeploy.deploymentService
    const input = { params: { app_id } }
    const listKey = deployments.listAppEnvironments.queryOptions({ input }).queryKey
    const detailKey = deployments.getBuiltInSuspension.queryOptions({ input }).queryKey
    await Promise.all(
      [listKey, detailKey].map((queryKey) => client.cancelQueries({ queryKey, exact: true })),
    )
    client.setQueryData(
      listKey,
      (current) => current && { ...current, built_in_suspension: suspension },
    )
    client.setQueryData(detailKey, { suspension })
  }
  const deploymentSuspensionKeys = ({
    app_id,
    environment_id,
  }: {
    app_id: string
    environment_id: string
  }) => [
    ...deploymentKeys({ app_id, environment_id }),
    consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryKey({
      input: { params: { app_id } },
    }),
  ]

  return {
    appDeploy: {
      accessService: {
        updateEnvironmentApi: {
          mutationOptions: {
            onSuccess: async (updated, variables, _result, context) => {
              const { app_id, environment_id } = variables.params
              const accessKey =
                consoleQuery.enterprise.appDeploy.accessService.getEnvironmentApi.queryOptions({
                  input: { params: { app_id, environment_id } },
                }).queryKey
              const list =
                consoleQuery.enterprise.appDeploy.deploymentService.listEnvironmentDeployments.queryOptions(
                  {
                    input: { params: { app_id } },
                  },
                )
              const detail =
                consoleQuery.enterprise.appDeploy.deploymentService.getEnvironmentDeployment.queryOptions(
                  {
                    input: { params: { app_id, environment_id } },
                  },
                )
              // Reads started before the save must not overwrite what it writes.
              await Promise.all(
                [accessKey, list.queryKey, detail.queryKey].map((queryKey) =>
                  context.client.cancelQueries({ queryKey, exact: true }),
                ),
              )
              context.client.setQueryData(accessKey, updated)
              context.client.setQueryData(
                list.queryKey,
                (current) =>
                  current && {
                    ...current,
                    environment_deployments: current.environment_deployments.map((deployment) =>
                      deployment.environment.id === environment_id
                        ? {
                            ...deployment,
                            access: { ...deployment.access, enable_api: updated.enabled },
                          }
                        : deployment,
                    ),
                  },
              )
              context.client.setQueryData(
                detail.queryKey,
                (current) =>
                  current && {
                    ...current,
                    environment_deployment: {
                      ...current.environment_deployment,
                      access: {
                        ...current.environment_deployment.access,
                        enable_api: updated.enabled,
                      },
                    },
                  },
              )
              void invalidateQueryKeys(context.client, [list.queryKey, detail.queryKey])
            },
          },
        },
        createEnvironmentMcpServer: {
          mutationOptions: {
            onSuccess: async (created, { params }, _result, { client }) => {
              const queryKey = mcpServerKey(params)
              await client.cancelQueries({ queryKey, exact: true })
              client.setQueryData(queryKey, created)
            },
          },
        },
        updateEnvironmentMcpServer: {
          mutationOptions: {
            onSuccess: async (updated, { params }, _result, { client }) => {
              const queryKey = mcpServerKey(params)
              await client.cancelQueries({ queryKey, exact: true })
              client.setQueryData(queryKey, updated)
              return invalidateQueryKeys(client, deploymentKeys(params))
            },
          },
        },
        refreshEnvironmentMcpServer: {
          mutationOptions: {
            onSuccess: async (refreshed, { params }, _result, { client }) => {
              const queryKey = mcpServerKey(params)
              await client.cancelQueries({ queryKey, exact: true })
              client.setQueryData(queryKey, refreshed)
            },
          },
        },
        updateEnvironmentTriggerNode: {
          mutationOptions: {
            onSuccess: (_updated, { params }, _result, { client }) =>
              invalidateQueryKeys(client, [
                ...deploymentKeys(params),
                consoleQuery.enterprise.appDeploy.accessService.listEnvironmentTriggers.queryKey({
                  input: {
                    params: { app_id: params.app_id, environment_id: params.environment_id },
                  },
                }),
              ]),
          },
        },
        updateEnvironmentSite: {
          mutationOptions: {
            onSuccess: async (updated, variables, _result, context) => {
              const { app_id, environment_id } = variables.params
              const accessKey =
                consoleQuery.enterprise.appDeploy.accessService.getEnvironmentSite.queryOptions({
                  input: { params: { app_id, environment_id } },
                }).queryKey
              const list =
                consoleQuery.enterprise.appDeploy.deploymentService.listEnvironmentDeployments.queryOptions(
                  {
                    input: { params: { app_id } },
                  },
                )
              const detail =
                consoleQuery.enterprise.appDeploy.deploymentService.getEnvironmentDeployment.queryOptions(
                  {
                    input: { params: { app_id, environment_id } },
                  },
                )
              // Reads started before the save must not overwrite what it writes.
              await Promise.all(
                [accessKey, list.queryKey, detail.queryKey].map((queryKey) =>
                  context.client.cancelQueries({ queryKey, exact: true }),
                ),
              )
              context.client.setQueryData(accessKey, updated)
              context.client.setQueryData(
                list.queryKey,
                (current) =>
                  current && {
                    ...current,
                    environment_deployments: current.environment_deployments.map((deployment) =>
                      deployment.environment.id === environment_id
                        ? {
                            ...deployment,
                            access: { ...deployment.access, enable_site: updated.enabled },
                          }
                        : deployment,
                    ),
                  },
              )
              context.client.setQueryData(
                detail.queryKey,
                (current) =>
                  current && {
                    ...current,
                    environment_deployment: {
                      ...current.environment_deployment,
                      access: {
                        ...current.environment_deployment.access,
                        enable_site: updated.enabled,
                      },
                    },
                  },
              )
              void invalidateQueryKeys(context.client, [list.queryKey, detail.queryKey])
            },
          },
        },
        updateEnvironmentWebAppAccessMode: {
          mutationOptions: {
            onSuccess: async (site, { params }, _result, { client }) => {
              const input = {
                params: { app_id: params.app_id, environment_id: params.environment_id },
              }
              const siteKey =
                consoleQuery.enterprise.appDeploy.accessService.getEnvironmentSite.queryKey({
                  input,
                })
              if (client.isFetching({ queryKey: siteKey, exact: true }))
                await client.cancelQueries({ queryKey: siteKey, exact: true })
              client.setQueryData(siteKey, site)
              // The site comes from the response; waits for the subjects the save may replace.
              return invalidateQueryKeys(client, [
                consoleQuery.enterprise.appDeploy.accessService.getEnvironmentWebAppSubjects.queryKey(
                  { input },
                ),
              ])
            },
          },
        },
        resetEnvironmentSiteAccessToken: {
          mutationOptions: {
            onSuccess: async (site, { params }, _result, { client }) => {
              const siteKey =
                consoleQuery.enterprise.appDeploy.accessService.getEnvironmentSite.queryKey({
                  input: {
                    params: { app_id: params.app_id, environment_id: params.environment_id },
                  },
                })
              if (client.isFetching({ queryKey: siteKey, exact: true }))
                await client.cancelQueries({ queryKey: siteKey, exact: true })
              client.setQueryData(siteKey, site)
            },
          },
        },
        createEnvironmentApiKey: {
          mutationOptions: {
            // Writes the new key into its list, so the one-time secret shows at once.
            onSuccess: async (created, variables, _result, context) => {
              const listKey =
                consoleQuery.enterprise.appDeploy.accessService.listEnvironmentApiKeys.queryKey({
                  input: { params: variables.params },
                })
              return addCreatedKeyToLists(context.client, listKey, created)
            },
          },
        },
        deleteEnvironmentApiKey: {
          mutationOptions: {
            // Waits for the key list it deletes from.
            onSuccess: (_data, variables, _result, context) =>
              invalidateQueryKeys(context.client, [
                consoleQuery.enterprise.appDeploy.accessService.listEnvironmentApiKeys.queryKey({
                  input: { params: variables.params },
                }),
              ]),
          },
        },
      },
      deploymentService: {
        deployWorkflow: {
          mutationOptions: {
            // Waits for the environment's deployment list and detail.
            onSuccess: (_data, variables, _result, context) => {
              const { app_id, environment_id } = variables.params
              return invalidateQueryKeys(context.client, [
                consoleQuery.enterprise.appDeploy.deploymentService.listEnvironmentDeployments.queryKey(
                  { input: { params: { app_id } } },
                ),
                consoleQuery.enterprise.appDeploy.deploymentService.getEnvironmentDeployment.queryKey(
                  { input: { params: { app_id, environment_id } } },
                ),
              ])
            },
          },
        },
        suspendBuiltInApp: {
          mutationOptions: {
            onSuccess: ({ suspension }, { params }, _result, { client }) =>
              syncBuiltInSuspension(client, params.app_id, suspension),
          },
        },
        resumeBuiltInApp: {
          mutationOptions: {
            onSuccess: ({ suspension }, { params }, _result, { client }) =>
              syncBuiltInSuspension(client, params.app_id, suspension),
          },
        },
        suspendDeployment: {
          mutationOptions: {
            onSuccess: (_data, { params }, _result, { client }) =>
              invalidateQueryKeys(client, deploymentSuspensionKeys(params)),
          },
        },
        resumeDeployment: {
          mutationOptions: {
            onSuccess: (_data, { params }, _result, { client }) =>
              invalidateQueryKeys(client, deploymentSuspensionKeys(params)),
          },
        },
        undeployWorkflow: {
          mutationOptions: {
            // Waits for the environment's deployment list and detail.
            onSuccess: (_data, variables, _result, context) => {
              const { app_id, environment_id } = variables.params
              return invalidateQueryKeys(context.client, [
                consoleQuery.enterprise.appDeploy.deploymentService.listEnvironmentDeployments.queryKey(
                  { input: { params: { app_id } } },
                ),
                consoleQuery.enterprise.appDeploy.deploymentService.getEnvironmentDeployment.queryKey(
                  { input: { params: { app_id, environment_id } } },
                ),
              ])
            },
          },
        },
      },
    },
  }
}
