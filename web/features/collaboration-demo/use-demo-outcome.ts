import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import {
  billingPermissionsErrorAtom,
  billingPermissionsLoadingAtom,
  canChangePlanAtom,
} from '@/app/components/billing/permissions'
import { currentWorkspaceLoadingAtom } from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'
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
