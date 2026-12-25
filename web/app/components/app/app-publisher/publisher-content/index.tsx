import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { AppPublisherProps } from '../types'
import type { WorkflowKind } from '@/types/workflow'
import { Sheet } from '@langgenius/dify-ui/sheet'
import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SuspensionNotice } from '@/app/components/app/deploy/shared/suspension-notice'
import { toDeploymentVersion } from '@/app/components/app/deploy/utils/version'
import { WorkflowToolSheetContent } from '@/app/components/tools/workflow-tool'
import { EditWorkflowToolSheetContent } from '@/app/components/tools/workflow-tool/edit-sheet-content'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import { AccessMode } from '@/models/access-control'
import { consoleQuery } from '@/service/console'
import { upgradeHighlightStyle } from '../built-in-publisher/constants'
import { WorkflowKindChangeDialog } from '../built-in-publisher/workflow-kind-change-dialog'
import { PublisherEnvironmentTabs } from '../environment-tabs'
import { useRefreshAppEnvironmentsAfterPublisherDeploymentPolling } from '../hooks/use-refresh-app-environments-after-deployment-polling'
import {
  addPublisherEnvironmentAtom,
  appPublisherEnvironmentsAtom,
  BUILT_IN_ENVIRONMENT_ID,
  joinedPublisherEnvironmentIdsAtom,
  selectedEnvironmentDeploymentAtom,
  selectedEnvironmentDeploymentIsErrorAtom,
  selectedEnvironmentDeploymentIsLoadingAtom,
  selectedPublisherEnvironmentAtom,
  selectedPublisherEnvironmentIdAtom,
} from '../state'
import { getDisabledFunctionTooltip, getPublisherAppUrl } from '../utils'
import VersionInfoModal from '../version-info-modal'
import { PublisherPanel } from './publisher-panel'
import { useMarketplacePublish } from './use-marketplace-publish'
import { usePublishController } from './use-publish-controller'
import { useVersionInfo } from './use-version-info'
import { useWorkflowLaunch } from './use-workflow-launch'
import { useWorkflowTool } from './use-workflow-tool'

type PublisherContentProps = AppPublisherProps & {
  appDetail: AppDetailWithSite
  canViewAccessPoint: boolean
  open: boolean
  supportsMultiEnvironment: boolean
  onOpenStateChange: (open: boolean) => void
}

export function PublisherContent({
  appDetail,
  canViewAccessPoint,
  alignOffset,
  debugWithMultipleModel = false,
  disabled = false,
  draftUpdatedAt,
  hasTriggerNode = false,
  hasEndUserAuthTools = false,
  inputs,
  missingStartNode = false,
  multipleModelConfigs = [],
  onConvertWorkflowKind,
  onOpenStateChange,
  onPublish,
  onPublishEvaluation,
  onRefreshData,
  onRestore,
  onToggle,
  open,
  outputs,
  publishDisabled = false,
  publishedAt,
  startNodeLimitExceeded = false,
  supportsMultiEnvironment,
  toolPublished,
  workflowKindChangePending = false,
  workflowToolAvailable = true,
}: PublisherContentProps) {
  const { t } = useTranslation(['app', 'workflow', 'workflowHistory'])
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const [kindChangeTarget, setKindChangeTarget] = useState<WorkflowKind | null>(null)
  const environments = useAtomValue(appPublisherEnvironmentsAtom)
  const joinedEnvironmentIds = useAtomValue(joinedPublisherEnvironmentIdsAtom)
  const selectedEnvironmentId = useAtomValue(selectedPublisherEnvironmentIdAtom)
  const selectedEnvironment = useAtomValue(selectedPublisherEnvironmentAtom)
  const selectedEnvironmentDeployment = useAtomValue(selectedEnvironmentDeploymentAtom)
  const isSelectedEnvironmentDeploymentLoading = useAtomValue(
    selectedEnvironmentDeploymentIsLoadingAtom,
  )
  const isSelectedEnvironmentDeploymentError = useAtomValue(
    selectedEnvironmentDeploymentIsErrorAtom,
  )
  const addEnvironment = useSetAtom(addPublisherEnvironmentAtom)
  const selectEnvironment = useSetAtom(selectedPublisherEnvironmentIdAtom)

  useRefreshAppEnvironmentsAfterPublisherDeploymentPolling(appDetail.id)

  function closePublisher() {
    onOpenStateChange(false)
  }

  const publish = usePublishController({
    appId: appDetail.id,
    appMode: appDetail.mode,
    appName: appDetail.name,
    onClose: closePublisher,
    onPublish,
    onPublishEvaluation,
    onRestore,
    publishedAt,
    supportsMultiEnvironment,
  })

  function handleOpenChange(nextOpen: boolean) {
    if (disabled) {
      closePublisher()
      return
    }

    if (nextOpen) publish.resetPublished()
    onToggle?.(nextOpen)
    onOpenStateChange(nextOpen)
  }

  const workflowLaunch = useWorkflowLaunch(inputs)
  const marketplace = useMarketplacePublish(appDetail.id)
  const versionInfo = useVersionInfo({
    appId: appDetail.id,
    publishedWorkflow: publish.publishedWorkflow,
    onClosePublisher: closePublisher,
  })
  const workflowTool = useWorkflowTool({
    appDescription: appDetail.description,
    appIcon: appDetail.icon,
    appIconBackground: appDetail.icon_background,
    appIconType: appDetail.icon_type,
    appId: appDetail.id,
    appMode: appDetail.mode,
    appName: appDetail.name,
    appPublished: publish.published,
    hasPublishedVersion: publish.hasPublishedVersion,
    hasTriggerNode,
    hasEndUserAuthTools,
    inputs,
    onClosePublisher: closePublisher,
    onPublish: publish.publishWorkflowTool,
    onRefreshData,
    outputs,
    toolPublished,
    workflowToolAvailable,
  })
  const { app_base_url: appBaseURL = '', access_token: accessToken = '' } = appDetail.site ?? {}
  const appURL = getPublisherAppUrl({
    appBaseUrl: appBaseURL,
    accessToken: accessToken ?? '',
    mode: appDetail.mode,
  })
  const shouldLoadUserCanAccessApp = Boolean(
    appDetail.id && open && systemFeatures.webapp_auth.enabled,
  )
  const { data: userCanAccessApp } = useQuery(
    consoleQuery.enterprise.webAppAuth.isUserAllowedToAccessWebApp.queryOptions({
      input: shouldLoadUserCanAccessApp ? { query: { appId: appDetail.id } } : skipToken,
    }),
  )
  const noAccessPermission = Boolean(
    systemFeatures.webapp_auth.enabled &&
    appDetail.access_mode !== AccessMode.EXTERNAL_MEMBERS &&
    !userCanAccessApp?.result,
  )
  const disabledFunctionButton =
    !publish.currentPublishedAt || missingStartNode || noAccessPermission
  const disabledFunctionTooltip = getDisabledFunctionTooltip({
    t,
    publishedAt: publish.currentPublishedAt,
    missingStartNode,
    noAccessPermission,
  })
  const latestPublishedVersion = publish.isPublishedWorkflowSuccess
    ? publish.publishedWorkflow
      ? toDeploymentVersion(
          publish.publishedWorkflow,
          t(($) => $['versionHistory.defaultName'], { ns: 'workflowHistory' }),
          publish.publishedWorkflow.id,
        )
      : null
    : undefined
  const environmentTabs = supportsMultiEnvironment ? (
    <PublisherEnvironmentTabs
      environments={environments.map((environment) => ({
        id: environment.id,
        name: environment.display_name,
      }))}
      joinedEnvironmentIds={joinedEnvironmentIds}
      selectedEnvironmentId={selectedEnvironmentId}
      onAddEnvironment={addEnvironment}
      onSelectEnvironment={selectEnvironment}
    />
  ) : undefined
  const showBuiltInPublisher =
    !supportsMultiEnvironment || selectedEnvironmentId === BUILT_IN_ENVIRONMENT_ID

  return (
    <>
      <PublisherPanel
        builtInPublisher={{
          summary: {
            debugWithMultipleModel,
            draftUpdatedAt,
            environmentTabs,
            formatTimeFromNow,
            handlePublish: publish.handlePublish,
            handleRestore: publish.handleRestore,
            isChatApp: publish.isChatApp,
            isPublishing: publish.isPublishing,
            isWorkflowApp: publish.isWorkflowApp,
            multipleModelConfigs,
            onEditVersion: versionInfo.openEditor,
            publishDisabled,
            published: publish.published,
            publishedAt: publish.currentPublishedAt,
            startNodeLimitExceeded,
            suspensionNotice: (
              <SuspensionNotice
                appId={appDetail.id}
                environmentId={BUILT_IN_ENVIRONMENT_ID}
                variant="publish"
                canDeploy={supportsMultiEnvironment}
                enabled={systemFeatures.enable_app_deploy === true}
                preferListQuery={supportsMultiEnvironment}
              />
            ),
            upgradeHighlightStyle,
            versionInfo: publish.publishedWorkflow,
          },
          actions: {
            appDetail,
            appId: appDetail.id,
            appURL,
            canViewAccessPoint,
            disabledFunctionButton,
            disabledFunctionTooltip,
            handleOpenRunConfig: workflowLaunch.openDialog,
            hasTriggerNode,
            onRequestKindChange: onConvertWorkflowKind
              ? (targetKind) => {
                  // Close the publish menu so the confirmation is the only open layer.
                  onOpenStateChange(false)
                  setKindChangeTarget(targetKind)
                }
              : undefined,
            onPublishEvaluation: onPublishEvaluation ? publish.handlePublishEvaluation : undefined,
            marketplaceActionDisabled: !publish.currentPublishedAt,
            isPublishing: publish.isPublishing,
            published: publish.published,
            publishedAt: publish.currentPublishedAt,
            publishingToMarketplace: marketplace.isPublishing,
            showDeployAction: supportsMultiEnvironment,
            showMarketplaceAction: systemFeatures.enable_creators_platform,
            showRunConfig: workflowLaunch.hasHiddenVariables,
            showWorkflowTool: workflowTool.visible,
            toolPublished: workflowTool.published,
            workflowToolAvailable: workflowTool.availableForUser,
            workflowToolIsLoading: workflowTool.configuration.isLoading,
            workflowToolMessage: workflowTool.message,
            workflowToolTooltipMessage: workflowTool.tooltipMessage,
            workflowToolOutdated: workflowTool.configuration.outdated,
            workflowKindChangePending,
            onConfigureWorkflowTool: workflowTool.openDrawer,
            onPublishToMarketplace: marketplace.publish,
          },
        }}
        alignOffset={alignOffset}
        disabled={disabled}
        environmentPublisher={{
          appId: appDetail.id,
          canViewAccessPoint,
          deployment: selectedEnvironmentDeployment,
          environmentId: selectedEnvironmentId,
          environmentName:
            selectedEnvironment?.display_name ??
            selectedEnvironmentDeployment?.environment.display_name ??
            selectedEnvironmentId,
          environmentTabs,
          isEnvironmentInUse: selectedEnvironment?.in_use === true,
          isDeploymentError:
            isSelectedEnvironmentDeploymentError ||
            (selectedEnvironment?.in_use === false && publish.isPublishedWorkflowError),
          isDeploymentLoading:
            isSelectedEnvironmentDeploymentLoading ||
            (selectedEnvironment?.in_use === false && publish.isPublishedWorkflowLoading),
          latestVersion: latestPublishedVersion,
          onGoToPublish: () => selectEnvironment(BUILT_IN_ENVIRONMENT_ID),
        }}
        environmentPublisherKey={selectedEnvironmentId}
        open={open}
        showBuiltInPublisher={showBuiltInPublisher}
        workflowLaunch={{
          open: workflowLaunch.open,
          hiddenVariables: workflowLaunch.hiddenVariables,
          targetUrl: workflowLaunch.targetUrl,
          onOpenChange: workflowLaunch.onOpenChange,
        }}
        onOpenChange={handleOpenChange}
      />
      <WorkflowKindChangeDialog
        targetKind={kindChangeTarget}
        onCancel={() => setKindChangeTarget(null)}
        onConfirm={(targetKind) => {
          setKindChangeTarget(null)
          void Promise.resolve(onConvertWorkflowKind?.(targetKind)).catch(() => undefined)
        }}
      />
      {versionInfo.isOpen && (
        <VersionInfoModal
          isOpen={versionInfo.isOpen}
          versionInfo={publish.publishedWorkflow ?? undefined}
          onClose={versionInfo.closeEditor}
          onPublish={versionInfo.updateVersionInfo}
        />
      )}
      {workflowTool.canManageTools && (
        <Sheet
          open={workflowTool.drawer.open}
          disablePointerDismissal
          onOpenChange={(open) => {
            if (!open) workflowTool.closeDrawer()
          }}
        >
          {workflowTool.drawer.isAdd ? (
            <WorkflowToolSheetContent
              isAdd
              payload={workflowTool.configuration.createPayload}
              isSaving={workflowTool.configuration.isSaving}
              onCreate={workflowTool.configuration.handleCreate}
            />
          ) : (
            <EditWorkflowToolSheetContent
              tool={{ workflow_app_id: appDetail.id }}
              getPayload={workflowTool.configuration.getUpdatePayload}
              isSaving={workflowTool.configuration.isSaving}
              onSave={workflowTool.configuration.handleUpdate}
            />
          )}
        </Sheet>
      )}
    </>
  )
}
