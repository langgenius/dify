'use client'

import { skipToken, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

const BUILT_IN_ENVIRONMENT_ID = 'built-in'

export function useEnvironmentSuspended(
  appId: string | undefined,
  environmentId: string,
  {
    enabled = true,
    preferListQuery = true,
  }: {
    enabled?: boolean
    preferListQuery?: boolean
  } = {},
) {
  const isBuiltIn = environmentId === BUILT_IN_ENVIRONMENT_ID
  const useListQuery = !isBuiltIn || preferListQuery
  const listQuery = useQuery(
    consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryOptions({
      input: appId && enabled && useListQuery ? { params: { app_id: appId } } : skipToken,
    }),
  )
  const builtInQuery = useQuery(
    consoleQuery.enterprise.appDeploy.deploymentService.getBuiltInSuspension.queryOptions({
      input:
        appId && enabled && isBuiltIn && !useListQuery ? { params: { app_id: appId } } : skipToken,
    }),
  )

  if (!enabled || !appId) return false
  if (isBuiltIn) {
    if (useListQuery)
      return Boolean(
        listQuery.data?.built_in_suspension?.suspended ||
        listQuery.data?.built_in_suspension?.suspended_at,
      )
    return Boolean(
      builtInQuery.data?.suspension.suspended || builtInQuery.data?.suspension.suspended_at,
    )
  }

  return Boolean(
    listQuery.data?.data.some(
      (environment) => environment.id === environmentId && environment.suspended_at,
    ),
  )
}
