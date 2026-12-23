import type { WorkflowDslDialogHandles } from '../dsl/workflow-dsl-dialogs'
import type { Features as FeaturesData } from '@/app/components/base/features/types'
import type { WorkflowProps } from '@/app/components/workflow'
import type {
  CollaborationUpdate,
  JoinFailure,
} from '@/app/components/workflow/collaboration/types/collaboration'
import type { Shape as HooksStoreShape } from '@/app/components/workflow/hooks-store/store'
import type { Edge, Node } from '@/app/components/workflow/types'
import type { FetchWorkflowDraftResponse } from '@/types/workflow'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useReactFlow } from 'reactflow'
import { useFeatures, useFeaturesStore } from '@/app/components/base/features/hooks'
import { FILE_EXTS } from '@/app/components/base/prompt-editor/constants'
import { Workflow } from '@/app/components/workflow'
import {
  useWorkflowAppSelector,
  useWorkflowAppStore as useWorkflowStore,
} from '@/app/components/workflow-app/store/workflow'
import { collaborationManager } from '@/app/components/workflow/collaboration/core/collaboration-manager'
import { useCollaboration } from '@/app/components/workflow/collaboration/hooks/use-collaboration'
import { workflowAppIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import { HooksStoreContextProvider } from '@/app/components/workflow/hooks-store/provider'
import { useSetWorkflowVarsWithValue } from '@/app/components/workflow/hooks/use-fetch-workflow-inspect-vars'
import { useInspectVarsCrudCommon as useInspectVarsCrud } from '@/app/components/workflow/hooks/use-inspect-vars-crud-common'
import { useWorkflowUpdate } from '@/app/components/workflow/hooks/use-workflow-update'
import { useWorkflowNodeCatalog } from '@/app/components/workflow/node-catalog'
import HumanInputMigrationProvider from '@/app/components/workflow/nodes/human-input-v2/migration/provider'
import { useStore } from '@/app/components/workflow/store/workflow'
import { SupportUploadFileTypes } from '@/app/components/workflow/types'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { DifyBuilderProvider } from '@/features/dify-builder/editor'
import { DifyBuilderNodeDecoration } from '@/features/dify-builder/editor/node-decoration'
import { useWorkflowDifyBuilderEnabled } from '@/features/dify-builder/editor/use-enabled'
import { useDifyBuilderViewportInteraction } from '@/features/dify-builder/editor/use-viewport-interaction'
import dynamic from '@/next/dynamic'
import { consoleQuery } from '@/service/console'
import { getAppACLCapabilities } from '@/utils/permission'
import { useWorkflowDslExport } from '../dsl/use-workflow-dsl-export'
import { WorkflowDslDialogs } from '../dsl/workflow-dsl-dialogs'
import { fetchSettledDraft } from '../fetch-settled-draft'
import { useDraftReplacedNotice } from '../hooks/use-draft-replaced-notice'
import { useNodesSyncDraftByCanEdit } from '../hooks/use-nodes-sync-draft'
import { useWorkflowDraftGraphForCanvas } from '../hooks/use-workflow-draft-graph-for-canvas'
import { useWorkflowRefreshDraft } from '../hooks/use-workflow-refresh-draft'
import { useWorkflowRunByCanEdit } from '../hooks/use-workflow-run'
import { useWorkflowStartRun } from '../hooks/use-workflow-start-run'
import WorkflowChildren from './workflow-children'
import { WorkflowEditorLayout } from './workflow-editor-layout'
import WorkflowPanel from './workflow-panel'

const DifyBuilderPanel = dynamic(() => import('@/features/dify-builder/panel'), { ssr: false })

type WorkflowMainProps = Pick<WorkflowProps, 'nodes' | 'edges' | 'viewport'>
type WorkflowDataUpdatePayload = Pick<
  FetchWorkflowDraftResponse,
  'features' | 'conversation_variables' | 'environment_variables'
>
type VarsUpdateSnapshot = {
  generation: number
  response: FetchWorkflowDraftResponse
  syncRequest: number
}
const HIDDEN_SECRET_VALUE = '[__HIDDEN__]'
const GRAPH_RELOAD_RETRY_BASE_DELAY = 1000
const GRAPH_RELOAD_RETRY_MAX_DELAY = 30_000

const WorkflowMain = ({ nodes, edges, viewport }: WorkflowMainProps) => {
  const { t } = useTranslation(['workflow'] as const)
  const featuresStore = useFeaturesStore()
  const workflowStore = useWorkflowStore()
  const { appId } = useAtomValue(workflowAppIdentityAtom)
  const currentWorkspaceId = useAtomValue(currentWorkspaceIdAtom)
  const builderEnabled = useWorkflowDifyBuilderEnabled()
  const showBuilder =
    useWorkflowAppSelector((state) => state.showDifyBuilderPanel) && builderEnabled
  const onViewportInteraction = useDifyBuilderViewportInteraction()
  const renderNodeDecoration = useCallback(
    (nodeId: string) => <DifyBuilderNodeDecoration nodeId={nodeId} />,
    [],
  )
  const onWorkflowHistoryOpen = useCallback(() => {
    workflowStore.getState().setShowDifyBuilderPanel(false)
  }, [workflowStore])
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const containerRef = useRef<HTMLDivElement>(null)
  const [collaborationGraphState, setCollaborationGraphState] = useState({
    appId: null as string | null,
    isReady: false,
  })
  const [joinFailure, setJoinFailure] = useState<JoinFailure | null>(null)
  const reactFlow = useReactFlow()
  const { getWorkflowDraftGraphForCanvas } = useWorkflowDraftGraphForCanvas(appDetail.mode)

  const reactFlowStore = useMemo(
    () => ({
      getState: () => ({
        getNodes: () => reactFlow.getNodes(),
        // oxlint-disable-next-line dify/no-raw-reactflow-graph-write -- The collaboration manager applies CRDT imports to the canvas through this adapter.
        setNodes: (nodesToSet: Node[]) => reactFlow.setNodes(nodesToSet),
        getEdges: () => reactFlow.getEdges(),
        // oxlint-disable-next-line dify/no-raw-reactflow-graph-write -- The collaboration manager applies CRDT imports to the canvas through this adapter.
        setEdges: (edgesToSet: Edge[]) => reactFlow.setEdges(edgesToSet),
      }),
    }),
    [reactFlow],
  )
  const getDraftReplacementId = useCallback(
    () => workflowStore.getState().draftReplacementId,
    [workflowStore],
  )
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const appACLCapabilities = useMemo(
    () =>
      getAppACLCapabilities(appDetail.permission_keys, {
        currentUserId,
        resourceMaintainer: appDetail.maintainer,
        workspacePermissionKeys,
      }),
    [appDetail.maintainer, appDetail.permission_keys, currentUserId, workspacePermissionKeys],
  )
  const {
    startCursorTracking,
    stopCursorTracking,
    onlineUsers,
    cursors,
    isConnected,
    isEnabled: isCollaborationEnabled,
  } = useCollaboration(
    appId || '',
    appACLCapabilities.canEdit,
    reactFlowStore,
    getDraftReplacementId,
  )
  const isCollaborationGraphLoading =
    isCollaborationEnabled &&
    (collaborationGraphState.appId !== appId || !collaborationGraphState.isReady)
  const isWorkflowDataLoaded = useStore((state) => state.isWorkflowDataLoaded)
  const loadingPanelInset = useStore((state) =>
    isCollaborationGraphLoading ? state.rightPanelWidth : undefined,
  )
  const myUserId = useMemo(
    () => (isCollaborationEnabled && isConnected ? 'current-user' : null),
    [isCollaborationEnabled, isConnected],
  )

  const filteredCursors = Object.fromEntries(
    Object.entries(cursors).filter(([userId]) => userId !== myUserId),
  )

  useEffect(() => {
    if (!isCollaborationEnabled) return

    if (containerRef.current)
      startCursorTracking(containerRef as React.RefObject<HTMLElement>, reactFlow)

    return () => {
      stopCursorTracking()
    }
  }, [startCursorTracking, stopCursorTracking, reactFlow, isCollaborationEnabled])

  useEffect(() => {
    if (!appId || !isCollaborationEnabled) return

    return collaborationManager.onGraphReadyChange((isReady) => {
      setCollaborationGraphState({ appId, isReady })
    })
  }, [appId, isCollaborationEnabled])

  useEffect(() => {
    if (!appId || !isCollaborationEnabled) return
    return collaborationManager.onJoinFailure(setJoinFailure)
  }, [appId, isCollaborationEnabled])

  const handleWorkflowDataUpdate = useCallback(
    (payload: WorkflowDataUpdatePayload) => {
      const { features, conversation_variables, environment_variables } = payload
      if (features && featuresStore) {
        const { setFeatures } = featuresStore.getState()

        const transformedFeatures: FeaturesData = {
          file: {
            image: {
              enabled: !!features.file_upload?.image?.enabled,
              number_limits: features.file_upload?.image?.number_limits || 3,
              transfer_methods: features.file_upload?.image?.transfer_methods || [
                'local_file',
                'remote_url',
              ],
            },
            enabled: !!(features.file_upload?.enabled || features.file_upload?.image?.enabled),
            allowed_file_types: features.file_upload?.allowed_file_types || [
              SupportUploadFileTypes.image,
            ],
            allowed_file_extensions:
              features.file_upload?.allowed_file_extensions ||
              FILE_EXTS[SupportUploadFileTypes.image]!.map((ext) => `.${ext}`),
            allowed_file_upload_methods: features.file_upload?.allowed_file_upload_methods ||
              features.file_upload?.image?.transfer_methods || ['local_file', 'remote_url'],
            number_limits:
              features.file_upload?.number_limits ||
              features.file_upload?.image?.number_limits ||
              3,
          },
          opening: {
            enabled: !!features.opening_statement,
            opening_statement: features.opening_statement,
            suggested_questions: features.suggested_questions,
          },
          suggested: features.suggested_questions_after_answer || { enabled: false },
          speech2text: features.speech_to_text || { enabled: false },
          text2speech: features.text_to_speech || { enabled: false },
          citation: features.retriever_resource || { enabled: false },
          moderation: features.sensitive_word_avoidance || { enabled: false },
          annotationReply: features.annotation_reply || { enabled: false },
        }

        setFeatures(transformedFeatures)
      }
      if (conversation_variables) {
        const { setConversationVariables } = workflowStore.getState()
        setConversationVariables(conversation_variables)
      }
      if (environment_variables) {
        const { envSecrets, setEnvironmentVariables, setEnvSecrets } = workflowStore.getState()
        const nextEnvSecrets: Record<string, string> = {}
        const normalizedEnvironmentVariables = environment_variables.map((environmentVariable) => {
          if (environmentVariable.value_type !== 'secret') return environmentVariable

          nextEnvSecrets[environmentVariable.id] =
            environmentVariable.value === HIDDEN_SECRET_VALUE
              ? envSecrets[environmentVariable.id] || HIDDEN_SECRET_VALUE
              : typeof environmentVariable.value === 'string' ||
                  typeof environmentVariable.value === 'number' ||
                  typeof environmentVariable.value === 'boolean'
                ? String(environmentVariable.value)
                : JSON.stringify(environmentVariable.value)
          return { ...environmentVariable, value: HIDDEN_SECRET_VALUE }
        })
        setEnvSecrets(nextEnvSecrets)
        setEnvironmentVariables(normalizedEnvironmentVariables)
      }
    },
    [featuresStore, workflowStore],
  )

  const { doSyncWorkflowDraft, syncWorkflowDraftWhenPageClose } = useNodesSyncDraftByCanEdit(
    appACLCapabilities.canEdit,
  )
  const varsUpdateGenerationRef = useRef(0)
  const varsUpdateAppliedGenerationRef = useRef(0)
  const varsUpdateFailedGenerationRef = useRef(0)
  const varsUpdateLatestSuccessfulRef = useRef<VarsUpdateSnapshot | null>(null)
  const varsUpdateSyncRequestRef = useRef(0)
  const varsUpdateCompletedSyncRef = useRef(0)
  const { handleRefreshWorkflowDraft } = useWorkflowRefreshDraft()
  const showDraftReplacedNotice = useDraftReplacedNotice()
  const { handleUpdateWorkflowCanvas } = useWorkflowUpdate()
  const {
    handleBackupDraft,
    handleLoadBackupDraft,
    handleRestoreFromPublishedWorkflow,
    handleRun,
    handleStopRun,
  } = useWorkflowRunByCanEdit(appACLCapabilities.canEdit)

  useEffect(() => {
    if (!appId || !isCollaborationEnabled) return

    const applySnapshot = async (snapshot: VarsUpdateSnapshot) => {
      if (snapshot.generation <= varsUpdateAppliedGenerationRef.current) return

      handleWorkflowDataUpdate(snapshot.response)
      const { draftReplacementId } = workflowStore.getState()
      const replacementId = snapshot.response.graph.replacement_id ?? null
      if (
        replacementId !== draftReplacementId &&
        collaborationManager.requireGraphReload(draftReplacementId)
      )
        showDraftReplacedNotice(replacementId)
      varsUpdateAppliedGenerationRef.current = snapshot.generation
      if (
        snapshot.syncRequest > varsUpdateCompletedSyncRef.current &&
        collaborationManager.getIsLeader()
      ) {
        const saved = await doSyncWorkflowDraft(false, undefined, { forceLocal: true })
        if (saved)
          varsUpdateCompletedSyncRef.current = Math.max(
            varsUpdateCompletedSyncRef.current,
            snapshot.syncRequest,
          )
      }
    }

    const applyLatestSuccessfulSnapshot = async () => {
      const latestSuccessful = varsUpdateLatestSuccessfulRef.current
      if (latestSuccessful && latestSuccessful.generation > varsUpdateAppliedGenerationRef.current)
        await applySnapshot(latestSuccessful)
    }

    const unsubscribe = collaborationManager.onVarsAndFeaturesUpdate(
      async (_update: CollaborationUpdate) => {
        if (_update.data?.syncWorkflowDraft) varsUpdateSyncRequestRef.current++
        const updateGeneration = ++varsUpdateGenerationRef.current
        const syncRequest = varsUpdateSyncRequestRef.current
        try {
          const { response } = await fetchSettledDraft(appId, workflowStore)
          const snapshot = { generation: updateGeneration, response, syncRequest }
          if (
            !varsUpdateLatestSuccessfulRef.current ||
            updateGeneration > varsUpdateLatestSuccessfulRef.current.generation
          )
            varsUpdateLatestSuccessfulRef.current = snapshot
          if (varsUpdateGenerationRef.current !== updateGeneration) {
            if (varsUpdateFailedGenerationRef.current === varsUpdateGenerationRef.current)
              await applyLatestSuccessfulSnapshot()
            return
          }
          await applySnapshot(snapshot)
        } catch (error) {
          if (varsUpdateGenerationRef.current !== updateGeneration) return

          const latestSuccessful = varsUpdateLatestSuccessfulRef.current
          if (
            latestSuccessful &&
            latestSuccessful.generation > varsUpdateAppliedGenerationRef.current
          )
            await applySnapshot(latestSuccessful)

          const needsFreshSnapshot =
            syncRequest > varsUpdateCompletedSyncRef.current &&
            (!latestSuccessful || latestSuccessful.syncRequest < syncRequest)
          if (varsUpdateGenerationRef.current !== updateGeneration) return
          if (!needsFreshSnapshot) {
            varsUpdateFailedGenerationRef.current = updateGeneration
            await applyLatestSuccessfulSnapshot()
            if (!latestSuccessful) console.error('workflow vars and features update failed:', error)
            return
          }

          try {
            const { response } = await fetchSettledDraft(appId, workflowStore)
            const snapshot = { generation: updateGeneration, response, syncRequest }
            if (
              !varsUpdateLatestSuccessfulRef.current ||
              updateGeneration > varsUpdateLatestSuccessfulRef.current.generation
            )
              varsUpdateLatestSuccessfulRef.current = snapshot
            if (varsUpdateGenerationRef.current !== updateGeneration) {
              if (varsUpdateFailedGenerationRef.current === varsUpdateGenerationRef.current)
                await applyLatestSuccessfulSnapshot()
              return
            }
            await applySnapshot(snapshot)
          } catch (retryError) {
            if (varsUpdateGenerationRef.current === updateGeneration) {
              varsUpdateFailedGenerationRef.current = updateGeneration
              await applyLatestSuccessfulSnapshot()
            }
            console.error('workflow vars and features update failed:', retryError)
          }
        }
      },
    )

    return unsubscribe
  }, [
    appId,
    doSyncWorkflowDraft,
    handleWorkflowDataUpdate,
    isCollaborationEnabled,
    showDraftReplacedNotice,
    workflowStore,
  ])

  // Listen for workflow updates from other users
  useEffect(() => {
    if (!appId || !isCollaborationEnabled) return

    const unsubscribe = collaborationManager.onWorkflowUpdate(async () => {
      try {
        const { response, isShown } = await fetchSettledDraft(appId, workflowStore)
        const replacementId = response.graph?.replacement_id ?? null
        const { draftReplacementId } = workflowStore.getState()
        const isReplaced = replacementId !== draftReplacementId
        if (isReplaced && collaborationManager.requireGraphReload(draftReplacementId)) {
          handleWorkflowDataUpdate(response)
          return
        }

        if (response.hash)
          workflowStore.getState().setSyncWorkflowDraftHash(response.hash, response.graph)

        // Handle features, variables etc.
        handleWorkflowDataUpdate(response)

        // Update workflow canvas (nodes, edges, viewport)
        if (response.graph && !isShown)
          handleUpdateWorkflowCanvas({
            ...getWorkflowDraftGraphForCanvas(response.graph),
            replacementId,
          })
      } catch (error) {
        console.error('Failed to fetch updated workflow:', error)
      }
    })

    return unsubscribe
  }, [
    appId,
    getWorkflowDraftGraphForCanvas,
    handleWorkflowDataUpdate,
    handleUpdateWorkflowCanvas,
    isCollaborationEnabled,
    workflowStore,
  ])

  // The server directs this request to the selected saver. Do not gate it on the
  // local leader flag because the preceding status event may still be in flight.
  useEffect(() => {
    if (!appId || !isCollaborationEnabled) return

    const unsubscribe = collaborationManager.onSyncRequest(({ acknowledge }) => {
      if (!collaborationManager.canPersistLocalGraph()) {
        acknowledge({ success: false, error: 'Collaborative graph is not ready to save.' })
        return
      }

      void doSyncWorkflowDraft(false, undefined, { forceLocal: true })
        .then((result) => {
          acknowledge(
            result
              ? { success: true, hash: result.hash, updatedAt: result.updatedAt }
              : { success: false },
          )
        })
        .catch(() => {
          acknowledge({ success: false })
        })
    })

    return unsubscribe
  }, [appId, doSyncWorkflowDraft, isCollaborationEnabled])

  useEffect(() => {
    if (!appId || !isCollaborationEnabled) return

    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let disposed = false
    const unsubscribe = collaborationManager.onGraphReloadRequired(async (request) => {
      if (retryTimer) {
        clearTimeout(retryTimer)
        retryTimer = undefined
      }

      const isCurrent = () => !disposed && collaborationManager.isGraphReloadCurrent(request)
      const refreshed = await handleRefreshWorkflowDraft(false, {
        shouldApply: isCurrent,
        preserveViewport: builderEnabled && workflowStore.getState().builderViewportManuallyChanged,
      })
      if (!isCurrent()) return

      if (refreshed) {
        collaborationManager.replaceGraphFromReactFlow(request)
        return
      }

      const retryDelay = Math.min(
        GRAPH_RELOAD_RETRY_BASE_DELAY * 2 ** request.attempt,
        GRAPH_RELOAD_RETRY_MAX_DELAY,
      )
      retryTimer = setTimeout(() => {
        retryTimer = undefined
        collaborationManager.retryGraphReload(request)
      }, retryDelay)
    })

    return () => {
      disposed = true
      if (retryTimer) clearTimeout(retryTimer)
      unsubscribe()
    }
  }, [appId, builderEnabled, handleRefreshWorkflowDraft, isCollaborationEnabled, workflowStore])
  const {
    handleStartWorkflowRun,
    handleWorkflowStartRunInChatflow,
    handleWorkflowStartRunInWorkflow,
    handleWorkflowTriggerScheduleRunInWorkflow,
    handleWorkflowTriggerWebhookRunInWorkflow,
    handleWorkflowTriggerPluginRunInWorkflow,
    handleWorkflowRunAllTriggersInWorkflow,
  } = useWorkflowStartRun(handleRun, doSyncWorkflowDraft)
  const availableNodesMetaData = useWorkflowNodeCatalog()
  const [dslDialogs] = useState<WorkflowDslDialogHandles>(() => ({
    export: createAlertDialogHandle(),
    import: createDialogHandle(),
  }))
  const { exportDraft, exportDSL } = useWorkflowDslExport(doSyncWorkflowDraft)
  const handleExportDSL = useCallback(() => {
    void exportDraft().then((result) => {
      if (result.status === 'confirmation-required')
        dslDialogs.export.openWithPayload(result.secretEnvList)
    })
  }, [dslDialogs.export, exportDraft])
  const handleImportDSL = useCallback(() => {
    dslDialogs.import.open(null)
  }, [dslDialogs.import])
  const clearContextMenuTarget = useCallback(() => {
    workflowStore.setState({ contextMenuTarget: undefined })
  }, [workflowStore])

  const fileSettings = useFeatures((state) => state.features.file)

  const { fetchInspectVars } = useSetWorkflowVarsWithValue()
  const {
    hasNodeInspectVars,
    hasSetInspectVar,
    fetchInspectVarValue,
    editInspectVarValue,
    renameInspectVarName,
    appendNodeInspectVars,
    deleteInspectVar,
    deleteNodeInspectorVars,
    deleteAllInspectorVars,
    isInspectVarEdited,
    resetToLastRunVar,
    invalidateSysVarValues,
    resetConversationVar,
    invalidateConversationVarValues,
  } = useInspectVarsCrud()

  const hooksStore = useMemo(() => {
    return {
      onViewportInteraction,
      renderNodeDecoration,
      onWorkflowHistoryOpen,
      syncWorkflowDraftWhenPageClose,
      doSyncWorkflowDraft,
      handleRefreshWorkflowDraft,
      handleBackupDraft,
      handleLoadBackupDraft,
      handleRestoreFromPublishedWorkflow,
      handleRun,
      handleStopRun,
      handleStartWorkflowRun,
      handleWorkflowStartRunInChatflow,
      handleWorkflowStartRunInWorkflow,
      handleWorkflowTriggerScheduleRunInWorkflow,
      handleWorkflowTriggerWebhookRunInWorkflow,
      handleWorkflowTriggerPluginRunInWorkflow,
      handleWorkflowRunAllTriggersInWorkflow,
      availableNodesMetaData,
      fetchInspectVars,
      hasNodeInspectVars,
      hasSetInspectVar,
      fetchInspectVarValue,
      editInspectVarValue,
      renameInspectVarName,
      appendNodeInspectVars,
      deleteInspectVar,
      deleteNodeInspectorVars,
      deleteAllInspectorVars,
      isInspectVarEdited,
      resetToLastRunVar,
      invalidateSysVarValues,
      resetConversationVar,
      invalidateConversationVarValues,
      accessControl: {
        canEdit: appACLCapabilities.canEdit,
        canRun: appACLCapabilities.canTestAndRun,
        canImportExportDSL: appACLCapabilities.canImportExportDSL,
        canReleaseAndVersion: appACLCapabilities.canReleaseAndVersion,
      },
      fileSettings,
    }
  }, [
    onViewportInteraction,
    renderNodeDecoration,
    onWorkflowHistoryOpen,
    syncWorkflowDraftWhenPageClose,
    doSyncWorkflowDraft,
    handleRefreshWorkflowDraft,
    handleBackupDraft,
    handleLoadBackupDraft,
    handleRestoreFromPublishedWorkflow,
    handleRun,
    handleStopRun,
    handleStartWorkflowRun,
    handleWorkflowStartRunInChatflow,
    handleWorkflowStartRunInWorkflow,
    handleWorkflowTriggerScheduleRunInWorkflow,
    handleWorkflowTriggerWebhookRunInWorkflow,
    handleWorkflowTriggerPluginRunInWorkflow,
    handleWorkflowRunAllTriggersInWorkflow,
    availableNodesMetaData,
    fetchInspectVars,
    hasNodeInspectVars,
    hasSetInspectVar,
    fetchInspectVarValue,
    editInspectVarValue,
    renameInspectVarName,
    appendNodeInspectVars,
    deleteInspectVar,
    deleteNodeInspectorVars,
    deleteAllInspectorVars,
    isInspectVarEdited,
    resetToLastRunVar,
    invalidateSysVarValues,
    resetConversationVar,
    invalidateConversationVarValues,
    appACLCapabilities,
    fileSettings,
  ])

  const getCanvasSnapshot = useCallback(
    () => ({
      nodes: reactFlow.getNodes(),
      edges: reactFlow.getEdges(),
      isChatflow: appDetail.mode === 'advanced-chat',
    }),
    [appDetail.mode, reactFlow],
  )
  const prepareBuilderDraft = useCallback(
    async (saveDraft: boolean, signal: AbortSignal) => {
      signal.throwIfAborted()
      const state = workflowStore.getState()
      state.debouncedSyncWorkflowDraft.cancel?.()
      if (saveDraft) {
        const saved = await doSyncWorkflowDraft(true, { onError: () => {} })
        signal.throwIfAborted()
        if (!saved) throw new Error(t(($) => $['common.draftSaveFailed']))
      }
      state.setWorkflowDraftSyncPhase('builder')
    },
    [doSyncWorkflowDraft, t, workflowStore],
  )
  const refreshBuilderCanvas = useCallback(
    async (shouldApply: () => boolean) => {
      const previousHash = workflowStore.getState().syncWorkflowDraftHash
      const refreshed = await handleRefreshWorkflowDraft(false, {
        shouldApply,
        preserveViewport: true,
      })
      if (!shouldApply()) return 'superseded'
      if (!refreshed) return 'failed'
      const state = workflowStore.getState()
      if (isCollaborationEnabled && state.syncWorkflowDraftHash !== previousHash)
        collaborationManager.emitWorkflowUpdate(appId)
      state.setWorkflowDraftSyncPhase('idle')
      return 'refreshed'
    },
    [appId, handleRefreshWorkflowDraft, isCollaborationEnabled, workflowStore],
  )

  return (
    <DifyBuilderProvider
      appId={appId}
      canEdit={appACLCapabilities.canEdit}
      creationReady={
        isWorkflowDataLoaded &&
        (!isCollaborationEnabled ||
          (!isCollaborationGraphLoading && collaborationManager.canPersistLocalGraph()))
      }
      getCanvasSnapshot={getCanvasSnapshot}
      onSyncDraft={prepareBuilderDraft}
      onRefreshCanvas={refreshBuilderCanvas}
      tenantId={currentWorkspaceId}
      userId={currentUserId}
    >
      <WorkflowEditorLayout builderPanel={showBuilder ? DifyBuilderPanel : undefined}>
        <HooksStoreContextProvider {...(hooksStore as unknown as Partial<HooksStoreShape>)}>
          <HumanInputMigrationProvider canEdit={appACLCapabilities.canEdit}>
            <div
              ref={containerRef}
              className="relative size-full min-h-0 flex-1"
              inert={isCollaborationGraphLoading}
            >
              <Workflow
                nodes={nodes}
                edges={edges}
                viewport={viewport}
                onExportDSL={appACLCapabilities.canImportExportDSL ? handleExportDSL : undefined}
                onImportDSL={appACLCapabilities.canImportExportDSL ? handleImportDSL : undefined}
                onWorkflowDataUpdate={handleWorkflowDataUpdate}
                isCollaborationEnabled={isCollaborationEnabled}
                cursors={filteredCursors}
                myUserId={myUserId}
                onlineUsers={onlineUsers}
                sidePanel={<WorkflowPanel />}
              >
                <WorkflowChildren />
              </Workflow>
            </div>
            {appACLCapabilities.canImportExportDSL && (
              <WorkflowDslDialogs
                appId={appId}
                appMode={appDetail.mode}
                handles={dslDialogs}
                onBackup={exportDraft}
                onExport={exportDSL}
                onImport={clearContextMenuTarget}
              />
            )}
            {isCollaborationGraphLoading && (
              <div
                data-testid="collaboration-graph-loading"
                className={cn(
                  'absolute inset-0 flex items-start justify-center pt-16 transition-[opacity,visibility] delay-300 duration-150 motion-reduce:duration-0 starting:invisible starting:opacity-0',
                  !joinFailure && 'cursor-wait',
                )}
                style={{ paddingInlineEnd: loadingPanelInset }}
              >
                <div
                  role="status"
                  aria-live="polite"
                  className="flex items-center gap-1.5 rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg-blur px-3 py-2 system-xs-medium text-text-secondary shadow-lg backdrop-blur-[5px]"
                >
                  {joinFailure ? (
                    <>
                      <span>
                        {joinFailure === 'denied'
                          ? t(($) => $['collaboration.joinDenied'], { ns: 'workflow' })
                          : t(($) => $['collaboration.joinUnavailable'], { ns: 'workflow' })}
                      </span>
                      {joinFailure !== 'session_unavailable' && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => window.location.reload()}
                        >
                          {t(($) => $['collaboration.reloadPage'], { ns: 'workflow' })}
                        </Button>
                      )}
                    </>
                  ) : (
                    <>
                      <span
                        aria-hidden="true"
                        className="i-ri-loader-4-line size-4 animate-spin text-text-accent motion-reduce:animate-none"
                      />
                      <span>{t(($) => $['common.syncingData'], { ns: 'workflow' })}</span>
                    </>
                  )}
                </div>
              </div>
            )}
          </HumanInputMigrationProvider>
        </HooksStoreContextProvider>
      </WorkflowEditorLayout>
    </DifyBuilderProvider>
  )
}

export default WorkflowMain
