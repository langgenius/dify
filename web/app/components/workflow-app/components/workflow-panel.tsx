import type { PanelProps } from '@/app/components/workflow/panel'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { memo, useCallback, useMemo, useRef, useState } from 'react'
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
import dynamic from '@/next/dynamic'
import { consoleQuery } from '@/service/console'
import { getAppACLCapabilities } from '@/utils/permission'

const MessageLogModal = dynamic(() => import('@/app/components/workflow/run/message-log-modal'), {
  ssr: false,
})
const Record = dynamic(() => import('@/app/components/workflow/panel/record'), {
  ssr: false,
})
const ChatRecord = dynamic(() => import('@/app/components/workflow/panel/chat-record'), {
  ssr: false,
})
const DebugAndPreview = dynamic(() => import('@/app/components/workflow/panel/debug-and-preview'), {
  ssr: false,
})
const WorkflowPreview = dynamic(() => import('@/app/components/workflow/panel/workflow-preview'), {
  ssr: false,
})
const ChatVariablePanel = dynamic(
  () => import('@/app/components/workflow/panel/chat-variable-panel'),
  {
    ssr: false,
  },
)
const GlobalVariablePanel = dynamic(
  () => import('@/app/components/workflow/panel/global-variable-panel'),
  {
    ssr: false,
  },
)

const WorkflowPanelOnLeft = ({ appId }: { appId: string }) => {
  const messageLogItem = useStore((state) => state.messageLogItem)
  const setMessageLogItem = useStore((state) => state.setMessageLogItem)
  const [hasOpenedMessageLog, setHasOpenedMessageLog] = useState(() => Boolean(messageLogItem))

  if (messageLogItem && !hasOpenedMessageLog) setHasOpenedMessageLog(true)

  return hasOpenedMessageLog ? (
    <MessageLogModal
      source="preview"
      open={Boolean(messageLogItem)}
      appId={appId}
      fixedWidth
      width={400}
      currentLogItem={messageLogItem}
      onCancel={() => setMessageLogItem(undefined)}
    />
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
      {historyWorkflowData && !isChatflow && <Record />}
      {historyWorkflowData && isChatflow && <ChatRecord />}
      {showDebugAndPreviewPanel && isChatflow && <DebugAndPreview />}
      {showDebugAndPreviewPanel && !isChatflow && (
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
      )}
      {showChatVariablePanel && isChatflow && <ChatVariablePanel />}
      {showGlobalVariablePanel && <GlobalVariablePanel />}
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
