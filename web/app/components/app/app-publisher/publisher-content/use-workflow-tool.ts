import type { AppMode } from '@dify/contracts/api/console/apps/types.gen'
import type { AppPublisherPublishParams } from '../types'
import type { WorkflowToolOutputVariable } from '@/app/components/tools/types'
import type { InputVar } from '@/app/components/workflow/types'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCanManageTools } from '@/app/components/tools/hooks/use-tool-permissions'
import { useConfigureButton } from '@/app/components/tools/workflow-tool/hooks/use-configure-button'
import { appDefaultIconBackground } from '@/config'

type UseWorkflowToolParams = {
  appDescription?: string
  appIcon?: string | null
  appIconBackground?: string | null
  appIconType?: string | null
  appId?: string
  appMode?: AppMode
  appName?: string
  appPublished: boolean
  hasPublishedVersion: boolean
  hasTriggerNode: boolean
  hasEndUserAuthTools: boolean
  inputs?: InputVar[]
  outputs?: WorkflowToolOutputVariable[]
  toolPublished?: boolean
  workflowToolAvailable: boolean
  onClosePublisher: () => void
  onPublish: (params?: AppPublisherPublishParams) => Promise<void>
  onRefreshData?: () => void
}

export function useWorkflowTool({
  appDescription,
  appIcon,
  appIconBackground,
  appIconType,
  appId,
  appMode,
  appName,
  appPublished,
  hasPublishedVersion,
  hasTriggerNode,
  hasEndUserAuthTools,
  inputs,
  onClosePublisher,
  onPublish,
  onRefreshData,
  outputs,
  toolPublished,
  workflowToolAvailable,
}: UseWorkflowToolParams) {
  const { t } = useTranslation(['workflow'] as const)
  // Creating the tool publishes it, so the drawer keeps the mode it opened in while it closes.
  const [drawer, setDrawer] = useState({ open: false, isAdd: false })
  const canManageTools = useCanManageTools()
  const visible = appMode === 'workflow' && !hasTriggerNode
  const published = Boolean(toolPublished)
  const availableForUser = workflowToolAvailable && canManageTools && !hasEndUserAuthTools
  const message =
    !hasEndUserAuthTools && (!hasPublishedVersion || !workflowToolAvailable)
      ? t(($) => $['common.workflowAsToolDisabledHint'], { ns: 'workflow' })
      : undefined
  const tooltipMessage = hasEndUserAuthTools
    ? t(($) => $['common.workflowAsToolEndUserAuth'], { ns: 'workflow' })
    : undefined
  const icon = {
    content: (appIconType === 'image' ? '🤖' : appIcon) || '🤖',
    background:
      (appIconType === 'image' ? appDefaultIconBackground : appIconBackground) ||
      appDefaultIconBackground,
  }

  function closeDrawer() {
    setDrawer((current) => ({ ...current, open: false }))
  }

  const configuration = useConfigureButton({
    enabled: visible && canManageTools,
    published,
    detailNeedUpdate: published && appPublished,
    workflowAppId: appId ?? '',
    icon,
    name: appName ?? '',
    description: appDescription ?? '',
    inputs,
    outputs,
    handlePublish: onPublish,
    onRefreshData,
    onConfigured: closeDrawer,
  })

  function openDrawer() {
    if (!hasPublishedVersion || !availableForUser) return

    onClosePublisher()
    if (published) configuration.refreshDetail()
    setDrawer({ open: true, isAdd: !published })
  }

  return {
    availableForUser,
    canManageTools,
    closeDrawer,
    configuration,
    drawer,
    message,
    tooltipMessage,
    openDrawer,
    published,
    visible,
  }
}
