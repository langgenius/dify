'use client'

import type { AgentConfigSnapshotSummaryResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { ReactNode } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PlanUpgradeDialogContent } from '@/app/components/billing/plan-upgrade-dialog-content'
import { toast } from '@/app/notifications'
import { useAgentPermissions } from '@/features/agent-v2/permissions'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'

type RestoreActions = {
  requestRestore: (version: AgentConfigSnapshotSummaryResponse) => void
  canRestore: boolean
  disabled: boolean
  isPending: boolean
}

export function AgentVersionRestore({
  agentId,
  onBeforeRestore,
  disabled: externallyDisabled = false,
  onRestored,
  children,
}: {
  children: (actions: RestoreActions) => ReactNode
  agentId: string
  disabled?: boolean
  onBeforeRestore?: () => void | Promise<void>
  onRestored?: () => void | Promise<void>
}) {
  const { t } = useTranslation(['agentV2', 'billing', 'common', 'workflowHistory'])
  const { canReleaseAndVersion: canRestore } = useAgentPermissions(agentId)
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const [upgradeDialog] = useState(() => createDialogHandle())
  const [confirmDialog] = useState(() =>
    createAlertDialogHandle<AgentConfigSnapshotSummaryResponse>(),
  )
  const showUpgrade = deploymentEdition === 'CLOUD' && plan === 'sandbox'
  const disabled =
    externallyDisabled || !canRestore || (deploymentEdition === 'CLOUD' && plan === undefined)
  const mutation = useMutation(
    consoleQuery.agent.byAgentId.versions.byVersionId.restore.post.mutationOptions({
      meta: { errorToast: false },
      onMutate: async () => {
        await onBeforeRestore?.()
      },
      onError: (error) => {
        toast.error(getErrorMessage(error) ?? t(($) => $['api.actionFailed'], { ns: 'common' }))
      },
    }),
  )

  const requestRestore = (selectedVersion: AgentConfigSnapshotSummaryResponse) => {
    if (disabled || mutation.isPending) return
    if (showUpgrade) {
      upgradeDialog.open(null)
      return
    }
    confirmDialog.openWithPayload(selectedVersion)
  }

  const confirmRestore = (targetVersion: AgentConfigSnapshotSummaryResponse) => {
    if (disabled || mutation.isPending) return
    if (showUpgrade) {
      confirmDialog.close()
      upgradeDialog.open(null)
      return
    }
    // Per-call callbacks run after the restore policy has reloaded the agent and its
    // composer, so the editor rebases onto the restored config, not the old draft.
    mutation.mutate(
      { params: { agent_id: agentId, version_id: targetVersion.id } },
      {
        onSuccess: async () => {
          await onRestored?.()
          confirmDialog.close()
          toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
        },
      },
    )
  }

  return (
    <>
      {children({
        requestRestore,
        isPending: mutation.isPending,
        disabled: disabled || mutation.isPending,
        canRestore,
      })}
      <Dialog handle={upgradeDialog}>
        <PlanUpgradeDialogContent
          title={t(($) => $['upgrade.agentRestore.title'], { ns: 'billing' })}
          description={t(($) => $['upgrade.agentRestore.description'], { ns: 'billing' })}
        />
      </Dialog>
      <AlertDialog
        handle={confirmDialog}
        onOpenChange={(open, details) => {
          if (!open && mutation.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        {({ payload }) => {
          const versionLabel = payload
            ? payload.version_note ||
              t(($) => $['agentDetail.versionHistory.versionName'], { version: payload.version })
            : ''

          return (
            <AlertDialogContent>
              {payload && (
                <>
                  <AlertDialogHeader>
                    <AlertDialogTitle>
                      {`${t(($) => $['agentDetail.versionHistory.restore'])} ${versionLabel}`}
                    </AlertDialogTitle>
                    <AlertDialogDescription>
                      {t(($) => $['versionHistory.restorationTip'], { ns: 'workflowHistory' })}
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  <AlertDialogFooter>
                    <AlertDialogCancelButton disabled={mutation.isPending}>
                      {t(($) => $['operation.cancel'], { ns: 'common' })}
                    </AlertDialogCancelButton>
                    <AlertDialogConfirmButton
                      tone="default"
                      disabled={disabled || mutation.isPending}
                      loading={mutation.isPending}
                      onClick={() => confirmRestore(payload)}
                    >
                      {t(($) => $['agentDetail.versionHistory.restore'])}
                    </AlertDialogConfirmButton>
                  </AlertDialogFooter>
                </>
              )}
            </AlertDialogContent>
          )
        }}
      </AlertDialog>
    </>
  )
}
