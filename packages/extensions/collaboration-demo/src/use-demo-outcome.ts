import {
  billingPermissionsErrorAtom,
  billingPermissionsLoadingAtom,
  canChangePlanAtom,
} from '@dify/web-sdk/billing'
import { consoleQuery } from '@dify/web-sdk/console'
import { currentWorkspaceLoadingAtom } from '@dify/web-sdk/state'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { getDemoEndState } from './end-state'

export function useDemoOutcome() {
  const canManageBilling = useAtomValue(canChangePlanAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const billingPermissionsLoading = useAtomValue(billingPermissionsLoadingAtom)
  const billingPermissionsError = useAtomValue(billingPermissionsErrorAtom)
  const features = useQuery(consoleQuery.features.get.queryOptions())

  return getDemoEndState({
    features: features.data
      ? {
          status: 'success',
          collaborationEnabled: features.data.workflow_collaboration_enabled === true,
          upgradeAvailable: features.data.workflow_collaboration_upgrade_available === true,
        }
      : features.isError
        ? { status: 'error' }
        : { status: 'pending' },
    billingPermission:
      workspaceLoading || billingPermissionsLoading
        ? { status: 'pending' }
        : billingPermissionsError
          ? { status: 'error' }
          : { status: 'ready', canManageBilling },
  })
}
