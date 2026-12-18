'use client'

import type { DialogContentProps, DialogHandle } from '@langgenius/dify-ui/dialog'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { PlanLimitDialog } from '../plan-limit/dialog'

type AnnotationCreationLimitDialogProps = {
  handle: DialogHandle
  finalFocus?: DialogContentProps['finalFocus']
}

export function AnnotationCreationLimitDialog({
  handle,
  finalFocus,
}: AnnotationCreationLimitDialogProps) {
  const { t } = useTranslation(['billing'])
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const canUpgrade = deploymentEdition === 'CLOUD' && isWorkspaceManager

  return (
    <PlanLimitDialog
      handle={handle}
      backdropProps={{ forceRender: true }}
      finalFocus={finalFocus}
      title={t(($) => $['planLimit.annotationTitle'])}
      description={
        canUpgrade
          ? t(($) => $['planLimit.annotationUpgradeDescription'])
          : t(($) => $['planLimit.annotationContactAdminDescription'])
      }
      upgradeLabelKey={canUpgrade ? undefined : null}
    />
  )
}
