import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { PlanUpgradeModal } from '@/app/components/billing/plan-upgrade-modal'
import { getEditorResourceId } from '@/app/components/workflow/editor-resource/resource'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { getWorkflowVersionName } from '@/app/components/workflow/utils/version'
import { toast } from '@/app/notifications'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import {
  lastRunQueryKey,
  restoreWorkflowMutationOptions,
  workflowVersionHistoryKey,
} from '@/service/workflow-queries'
import { useWorkflowRefreshDraft } from '../hooks/use-workflow-refresh-draft'
import { useWorkflowRun } from '../hooks/use-workflow-run'
import { useStore, useWorkflowStore } from '../store/workflow'
import { WorkflowVersion } from '../types'
import RestoringTitle from './restoring-title'

export type HeaderInRestoringProps = {
  onRestoreSettled?: () => void
}
const HeaderInRestoring = ({ onRestoreSettled }: HeaderInRestoringProps) => {
  const { t } = useTranslation(['billing', 'workflow', 'workflowHistory'])
  const describeRequestError = useRequestErrorDescriber()
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const workflowStore = useWorkflowStore()
  const { data: userProfile } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile,
  })
  const resource = useAtomValue(editorResourceAtom)
  const resourceId = getEditorResourceId(resource)
  const queryClient = useQueryClient()
  const invalidAllLastRun = useCallback(
    () => invalidateQueryKeys(queryClient, [lastRunQueryKey(resource)]),
    [queryClient, resource],
  )
  const { deleteAllInspectVars } = workflowStore.getState()
  const currentVersion = useStore((s) => s.currentVersion)
  const setShowWorkflowVersionHistoryPanel = useStore((s) => s.setShowWorkflowVersionHistoryPanel)

  const { handleLoadBackupDraft } = useWorkflowRun()
  const { handleRefreshWorkflowDraft } = useWorkflowRefreshDraft()
  const { mutateAsync: restoreWorkflow } = useMutation(restoreWorkflowMutationOptions(resource))
  const resetWorkflowVersionHistory = useCallback(
    () => queryClient.resetQueries({ queryKey: workflowVersionHistoryKey(resource) }),
    [queryClient, resource],
  )
  const canRestore =
    !!currentVersion?.id && !!resourceId && currentVersion.version !== WorkflowVersion.Draft
  const isPlanUnavailable = deploymentEdition === 'CLOUD' && plan === undefined
  const requiresUpgrade = deploymentEdition === 'CLOUD' && plan === 'sandbox'
  const canEmitCollaborationEvents = resource.kind === 'app'

  const handleCancelRestore = useCallback(() => {
    handleLoadBackupDraft()
    workflowStore.setState({ isRestoring: false })
    setShowWorkflowVersionHistoryPanel(false)
  }, [workflowStore, handleLoadBackupDraft, setShowWorkflowVersionHistoryPanel])

  const emitRestoreIntent = useCallback(async () => {
    if (!currentVersion || !canEmitCollaborationEvents) return
    try {
      const { collaborationManager } = await import('../collaboration/core/collaboration-manager')
      collaborationManager.emitRestoreIntent({
        versionId: currentVersion.id,
        versionName: getWorkflowVersionName(
          currentVersion,
          t(($) => $['versionHistory.defaultName'], { ns: 'workflowHistory' }),
        ),
        initiatorUserId: userProfile.id,
        initiatorName: userProfile.name,
      })
    } catch (error) {
      console.error('Failed to emit restore intent:', error)
    }
  }, [canEmitCollaborationEvents, currentVersion, t, userProfile.id, userProfile.name])

  const emitRestoreComplete = useCallback(
    async (success: boolean, errorMessage?: string) => {
      if (!currentVersion || !canEmitCollaborationEvents) return
      try {
        const { collaborationManager } = await import('../collaboration/core/collaboration-manager')
        collaborationManager.emitRestoreComplete({
          versionId: currentVersion.id,
          success,
          ...(errorMessage ? { error: errorMessage } : {}),
        })
      } catch (error) {
        console.error('Failed to emit restore complete:', error)
      }
    },
    [canEmitCollaborationEvents, currentVersion],
  )

  const emitWorkflowUpdate = useCallback(async () => {
    if (!resourceId || !canEmitCollaborationEvents) return
    try {
      const { collaborationManager } = await import('../collaboration/core/collaboration-manager')
      collaborationManager.emitWorkflowUpdate(resourceId)
    } catch (error) {
      console.error('Failed to emit workflow update:', error)
    }
  }, [canEmitCollaborationEvents, resourceId])

  const handleRestore = useCallback(async () => {
    if (isPlanUnavailable || !canRestore || !currentVersion || requiresUpgrade) return

    setShowWorkflowVersionHistoryPanel(false)
    await emitRestoreIntent()

    try {
      await restoreWorkflow(currentVersion.id)
      workflowStore.setState({ isRestoring: false })
      workflowStore.setState({ backupDraft: undefined })
      handleRefreshWorkflowDraft()
      toast.success(t(($) => $['versionHistory.action.restoreSuccess'], { ns: 'workflowHistory' }))
      deleteAllInspectVars()
      invalidAllLastRun()
      await emitRestoreComplete(true)
      await emitWorkflowUpdate()
    } catch (error) {
      toast.error(
        describeRequestError(
          error,
          t(($) => $['versionHistory.action.restoreFailure'], { ns: 'workflowHistory' }),
        ),
      )
      await emitRestoreComplete(false, 'restore failed')
    } finally {
      resetWorkflowVersionHistory()
      onRestoreSettled?.()
    }
  }, [
    isPlanUnavailable,
    canRestore,
    currentVersion,
    requiresUpgrade,
    setShowWorkflowVersionHistoryPanel,
    emitRestoreIntent,
    restoreWorkflow,
    workflowStore,
    handleRefreshWorkflowDraft,
    t,
    describeRequestError,
    deleteAllInspectVars,
    invalidAllLastRun,
    emitRestoreComplete,
    emitWorkflowUpdate,
    resetWorkflowVersionHistory,
    onRestoreSettled,
  ])

  return (
    <>
      <div>
        <RestoringTitle />
      </div>
      <div className="flex items-center justify-end gap-x-2">
        {requiresUpgrade ? (
          <Dialog>
            <DialogTrigger
              disabled={isPlanUnavailable || !canRestore}
              render={
                <Button
                  variant="primary"
                  className="rounded-lg inset-ring-1 inset-ring-transparent dark:bg-white/10 dark:inset-ring-black/5 dark:backdrop-blur-xs"
                >
                  {t(($) => $['common.restore'], { ns: 'workflow' })}
                </Button>
              }
            />
            <PlanUpgradeModal
              title={t(($) => $['upgrade.workflowRestore.title'], { ns: 'billing' })}
              description={t(($) => $['upgrade.workflowRestore.description'], { ns: 'billing' })}
            />
          </Dialog>
        ) : (
          <Button
            onClick={handleRestore}
            disabled={isPlanUnavailable || !canRestore}
            variant="primary"
            className="rounded-lg inset-ring-1 inset-ring-transparent dark:bg-white/10 dark:inset-ring-black/5 dark:backdrop-blur-xs"
          >
            {t(($) => $['common.restore'], { ns: 'workflow' })}
          </Button>
        )}
        <Button
          onClick={handleCancelRestore}
          className="rounded-lg text-components-button-secondary-accent-text inset-ring-1 inset-ring-transparent dark:bg-white/10 dark:inset-ring-black/5 dark:backdrop-blur-xs"
        >
          <div className="flex items-center gap-x-0.5">
            <span aria-hidden="true" className="i-ri-history-line size-4" />
            <span className="px-0.5">{t(($) => $['common.exitVersions'], { ns: 'workflow' })}</span>
          </div>
        </Button>
      </div>
    </>
  )
}

export default HeaderInRestoring
