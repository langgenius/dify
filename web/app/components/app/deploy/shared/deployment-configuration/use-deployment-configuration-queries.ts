'use client'

import { skipToken, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

export function useDeploymentConfigurationQueries({
  appId,
  environmentId,
  workflowId,
}: {
  appId?: string
  environmentId: string
  workflowId: string
}) {
  const precheckQueryOptions =
    consoleQuery.enterprise.appDeploy.deploymentService.precheckWorkflowDeployment.queryOptions({
      input: appId
        ? {
            params: {
              app_id: appId,
              workflow_id: workflowId,
            },
          }
        : skipToken,
      retry: false,
    })
  const precheckQuery = useQuery(precheckQueryOptions)
  const precheck = precheckQuery.data
  const precheckPassed = precheck?.unsupported_nodes.length === 0

  const deploymentOptionsQueryOptions =
    consoleQuery.enterprise.appDeploy.deploymentService.getWorkflowDeploymentOptions.queryOptions({
      input: appId
        ? {
            params: {
              app_id: appId,
              environment_id: environmentId,
              workflow_id: workflowId,
            },
          }
        : skipToken,
      enabled: precheckPassed,
      retry: false,
    })
  const deploymentOptionsQuery = useQuery(deploymentOptionsQueryOptions)

  // Checking again in the background keeps the form and what is filled in. Deploying waits for the
  // check, also while it is paused offline, and stays off when it fails.
  const canDeploy =
    precheckPassed &&
    [precheckQuery, deploymentOptionsQuery].every(
      ({ fetchStatus, isSuccess }) => isSuccess && fetchStatus === 'idle',
    )

  return {
    canDeploy,
    deploymentOptions: precheckPassed ? deploymentOptionsQuery.data : undefined,
    // Both fail alike when the connection does.
    deploymentOptionsError:
      precheckPassed && !precheckQuery.error ? deploymentOptionsQuery.error : null,
    isLoadingDeploymentOptions: precheckPassed && deploymentOptionsQuery.isLoading,
    isPrecheckBlocked: Boolean(precheck?.unsupported_nodes.length),
    isPrechecking: precheckQuery.isLoading,
    precheck,
    precheckError: precheckQuery.error,
  }
}

export type DeploymentConfigurationQueryState = ReturnType<typeof useDeploymentConfigurationQueries>
