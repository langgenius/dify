import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import {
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
  const features = useQuery(consoleQuery.features.get.queryOptions())
  if (workspaceLoading || billingPermissionsLoading) return { kind: 'loading' } as const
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
    canManageBilling,
  })
}
