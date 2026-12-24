import type { PanelProps } from '@/app/components/workflow/panel'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { lazy, memo, Suspense, useCallback, useMemo, useRef, useState } from 'react'
import { useExportAppDsl } from '@/app/components/app/use-export-app-dsl'
import { selectEvaluationEntryVisible } from '@/app/components/evaluation/entry'
import { useWorkflowAppSelector as useStore } from '@/app/components/workflow-app/store/workflow'
import {
  isChatflowAtom,
  workflowAppIdentityAtom,
} from '@/app/components/workflow/editor-resource/state'
import Panel from '@/app/components/workflow/panel'
import CommentsPanel from '@/app/components/workflow/panel/comments-panel'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import BuilderFixButton from '@/features/dify-builder/fix-button'
import {
  difyBuilderAvailableAtom,
  difyBuilderCanStartFixAtom,
  difyBuilderStartRunFixAtom,
} from '@/features/dify-builder/state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getAppACLCapabilities } from '@/utils/permission'

const MessageLogModal = lazy(() => import('@/app/components/base/message-log-modal'))
const Record = lazy(() => import('@/app/components/workflow/panel/record'))
const ChatRecord = lazy(() => import('@/app/components/workflow/panel/chat-record'))
const DebugAndPreview = lazy(() => import('@/app/components/workflow/panel/debug-and-preview'))
const WorkflowPreview = lazy(() => import('@/app/components/workflow/panel/workflow-preview'))
const ChatVariablePanel = lazy(() => import('@/app/components/workflow/panel/chat-variable-panel'))
const GlobalVariablePanel = lazy(
  () => import('@/app/components/workflow/panel/global-variable-panel'),
)

const WorkflowPanelOnLeft = ({ appId }: { appId: string }) => {
  const messageLogItem = useStore((state) => state.messageLogItem)
  const setMessageLogItem = useStore((state) => state.setMessageLogItem)
  const [hasOpenedMessageLog, setHasOpenedMessageLog] = useState(() => Boolean(messageLogItem))

  if (messageLogItem && !hasOpenedMessageLog) setHasOpenedMessageLog(true)

  return hasOpenedMessageLog ? (
    <Suspense fallback={null}>
      <MessageLogModal
        open={Boolean(messageLogItem)}
        appId={appId}
        fixedWidth
        width={400}
        currentLogItem={messageLogItem}
        onCancel={() => setMessageLogItem(undefined)}
      />
    </Suspense>
  ) : null
}
// Mirrors the Evaluation entry in the app sidebar, minus Custom Evaluator workflows.
const useEvaluationHref = (appId: string) => {
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const { data: isEvaluationVisible = false } = useQuery(
    consoleQuery.features.get.queryOptions({ select: selectEvaluationEntryVisible }),
  )
  const { data: currentUserId } = useQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const { data: isRbacEnabled } = useQuery({
    ...systemFeaturesQueryOptions(),
    select: (data) => data.rbac_enabled,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  // Test Run only needs canTestAndRun, but the Evaluation page requires canViewLayout.
  const { canViewLayout } = getAppACLCapabilities(appDetail.permission_keys, {
    currentUserId,
    resourceMaintainer: appDetail.maintainer,
    workspacePermissionKeys,
    isRbacEnabled,
  })
  const canGuideToEvaluation =
    appDetail.mode === 'workflow' &&
    appDetail.workflow_kind !== 'evaluation' &&
    isEvaluationVisible &&
    canViewLayout

  return canGuideToEvaluation ? `/app/${appId}/evaluation` : undefined
}

const WorkflowPanelOnRight = ({ appId }: { appId: string }) => {
  const evaluationHref = useEvaluationHref(appId)
  const difyBuilderAvailable = useAtomValue(difyBuilderAvailableAtom)
  const canStartFix = useAtomValue(difyBuilderCanStartFixAtom)
  const startRunFix = useSetAtom(difyBuilderStartRunFixAtom)
  const isChatflow = useAtomValue(isChatflowAtom)
  const historyWorkflowData = useStore((s) => s.historyWorkflowData)
  const showDebugAndPreviewPanel = useStore((s) => s.showDebugAndPreviewPanel)
  const showChatVariablePanel = useStore((s) => s.showChatVariablePanel)
  const showGlobalVariablePanel = useStore((s) => s.showGlobalVariablePanel)
  const controlMode = useStore((s) => s.controlMode)

  return (
    <>
      {historyWorkflowData && !isChatflow && (
        <Suspense fallback={null}>
          <Record />
        </Suspense>
      )}
      {historyWorkflowData && isChatflow && (
        <Suspense fallback={null}>
          <ChatRecord />
        </Suspense>
      )}
      {showDebugAndPreviewPanel && isChatflow && (
        <Suspense fallback={null}>
          <DebugAndPreview />
        </Suspense>
      )}
      {showDebugAndPreviewPanel && !isChatflow && (
        <Suspense fallback={null}>
          <WorkflowPreview
            evaluationHref={evaluationHref}
            renderFailureActions={
              difyBuilderAvailable && !historyWorkflowData
                ? (runId) => (
                    <BuilderFixButton
                      disabled={!canStartFix}
                      onClick={() => void startRunFix(runId)}
                    />
                  )
                : undefined
            }
          />
        </Suspense>
      )}
      {showChatVariablePanel && isChatflow && (
        <Suspense fallback={null}>
          <ChatVariablePanel />
        </Suspense>
      )}
      {showGlobalVariablePanel && (
        <Suspense fallback={null}>
          <GlobalVariablePanel />
        </Suspense>
      )}
      {controlMode === 'comment' && <CommentsPanel />}
    </>
  )
}
const WorkflowPanel = () => {
  const { appId } = useAtomValue(workflowAppIdentityAtom)
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const { exportAppDsl } = useExportAppDsl()
  const isExportingRef = useRef(false)
  const handleExportDSL = useCallback(
    (workflowId: string) => {
      if (isExportingRef.current) return
      isExportingRef.current = true
      void exportAppDsl({
        appId: appDetail.id,
        appName: appDetail.name,
        includeSecret: false,
        workflowId,
      }).finally(() => {
        isExportingRef.current = false
      })
    },
    [appDetail.id, appDetail.name, exportAppDsl],
  )
  const versionHistoryPanelProps = useMemo(() => {
    return {
      latestVersionId: appDetail.workflow?.id,
      onExportDSL: handleExportDSL,
    }
  }, [appDetail.workflow?.id, handleExportDSL])

  const panelProps: PanelProps = useMemo(() => {
    return {
      components: {
        left: <WorkflowPanelOnLeft appId={appId} />,
        right: <WorkflowPanelOnRight appId={appId} />,
      },
      versionHistoryPanelProps,
    }
  }, [appId, versionHistoryPanelProps])

  return <Panel {...panelProps} />
}

export default memo(WorkflowPanel)
