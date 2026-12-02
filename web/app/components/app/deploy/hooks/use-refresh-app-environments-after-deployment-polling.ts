'use client'

import { hashKey, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { hasDeploymentsRequiringPolling } from '../utils/environment-deployment'

export function useRefreshAppEnvironmentsAfterDeploymentPolling(appId: string) {
  const queryClient = useQueryClient()

  useEffect(() => {
    const appEnvironmentsQuery =
      consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryOptions({
        input: {
          params: {
            app_id: appId,
          },
        },
      })
    const environmentDeploymentsQuery =
      consoleQuery.enterprise.appDeploy.deploymentService.listEnvironmentDeployments.queryOptions({
        input: {
          params: {
            app_id: appId,
          },
        },
      })
    const environmentDeploymentsQueryHash = hashKey(environmentDeploymentsQuery.queryKey)
    const isPolling = () => {
      const data = queryClient.getQueryData(environmentDeploymentsQuery.queryKey)

      return hasDeploymentsRequiringPolling(data?.environment_deployments ?? [])
    }
    let wasPolling = isPolling()

    return queryClient.getQueryCache().subscribe((event) => {
      if (
        event.type !== 'updated' ||
        event.action.type !== 'success' ||
        event.query.queryHash !== environmentDeploymentsQueryHash
      )
        return

      const isCurrentlyPolling = isPolling()
      if (wasPolling && !isCurrentlyPolling) {
        void invalidateQueryKeys(queryClient, [appEnvironmentsQuery.queryKey])
      }
      wasPolling = isCurrentlyPolling
    })
  }, [appId, queryClient])
}
