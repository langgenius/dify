'use client'

import type { WorkflowProps } from '@/app/components/workflow'
import type { Shape as HooksStoreShape } from '@/app/components/workflow/hooks-store/store'
import type { InputVar } from '@/models/pipeline'
import type { SnippetCanvasData, SnippetDetailPayload } from '@/models/snippet'
import type { SnippetDraftSyncPayload } from '@/types/snippet'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useShallow } from 'zustand/react/shallow'
import { WorkflowWithInnerContext } from '@/app/components/workflow'
import { snippetIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import { useSetWorkflowVarsWithValue } from '@/app/components/workflow/hooks/use-fetch-workflow-inspect-vars'
import { useInspectVarsCrudCommon as useInspectVarsCrud } from '@/app/components/workflow/hooks/use-inspect-vars-crud-common'
import { useWorkflowNodeCatalog } from '@/app/components/workflow/node-catalog'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { initialEdges, initialNodes } from '@/app/components/workflow/utils/workflow-init'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { useSnippetDraftStore } from '../draft-store'
import { useFileSettings } from '../hooks/use-file-settings'
import { useNodesSyncDraft } from '../hooks/use-nodes-sync-draft'
import { useSnippetRefreshDraft } from '../hooks/use-snippet-refresh-draft'
import { useSnippetRun } from '../hooks/use-snippet-run'
import { useSnippetStartRun } from '../hooks/use-snippet-start-run'
import { useSnippetDetailStore } from '../store'
import { canCreateAndModifySnippets } from '../utils/permission'
import { useSnippetDSL } from './hooks/use-snippet-dsl'
import { useSnippetInputFieldActions } from './hooks/use-snippet-input-field-actions'
import { useSnippetPublish } from './hooks/use-snippet-publish'
import SnippetChildren from './snippet-children'
import SnippetWorkflowPanel from './workflow-panel'

type SnippetMainProps = {
  payload: SnippetDetailPayload
  draftPayload: SnippetDetailPayload
  hasInitialDraftChanges: boolean
  hasPublishedWorkflow: boolean
  draftNodes: WorkflowProps['nodes']
  draftEdges: WorkflowProps['edges']
  draftViewport?: WorkflowProps['viewport']
} & Pick<WorkflowProps, 'nodes' | 'edges' | 'viewport'>

type SnippetMainContentProps = {
  snippetId: string
  canSave: boolean
  canEdit: boolean
  onBeforePublish: () => Promise<Omit<SnippetDraftSyncPayload, 'hash'> | void>
  onSaved: (syncedDraftPayload?: Omit<SnippetDraftSyncPayload, 'hash'> | void) => void
}

const unsupportedSnippetBlockTypes = new Set<BlockEnum>([
  BlockEnum.HumanInput,
  BlockEnum.HumanInputV2,
  BlockEnum.End,
  BlockEnum.KnowledgeRetrieval,
  BlockEnum.KnowledgeRetrievalV2,
])

type LocalDraftState = {
  payload: SnippetDetailPayload
  nodes: WorkflowProps['nodes']
  edges: WorkflowProps['edges']
  viewport?: WorkflowProps['viewport']
}

const hasSnippetDraftNodes = (payload?: Omit<SnippetDraftSyncPayload, 'hash'> | void) => {
  const nodes =
    payload?.graph && typeof payload.graph === 'object'
      ? (payload.graph as { nodes?: unknown }).nodes
      : undefined

  return Array.isArray(nodes) && nodes.length > 0
}

const SnippetMainContent = ({
  snippetId,
  canSave,
  canEdit,
  onBeforePublish,
  onSaved,
}: SnippetMainContentProps) => {
  const { t } = useTranslation(['snippet'])
  const { handlePublish, isPublishing } = useSnippetPublish({
    snippetId,
  })

  const handlePublishSnippet = useCallback(async () => {
    const syncedDraftPayload = await onBeforePublish()
    if (!syncedDraftPayload) return false

    if (!hasSnippetDraftNodes(syncedDraftPayload)) {
      toast.error(t(($) => $.emptyGraphSaveError))
      return false
    }

    const didSave = await handlePublish()
    if (didSave) onSaved(syncedDraftPayload)

    return didSave
  }, [handlePublish, onBeforePublish, onSaved, t])

  return (
    <SnippetChildren
      canSave={canSave}
      canEdit={canEdit}
      isPublishing={isPublishing}
      onPublish={handlePublishSnippet}
    />
  )
}

const SnippetMain = ({ draftPayload, draftNodes, draftEdges, draftViewport }: SnippetMainProps) => {
  const { snippetId } = useAtomValue(snippetIdentityAtom)
  const [localDraftState, setLocalDraftState] = useState<LocalDraftState>()
  const currentCanvasNodeCount = useStore(
    (state) => state.nodes.filter((node) => !node.data?._isTempNode).length,
  )
  const effectiveDraftPayload = localDraftState?.payload ?? draftPayload
  const effectiveDraftNodes = localDraftState?.nodes ?? draftNodes
  const effectiveDraftEdges = localDraftState?.edges ?? draftEdges
  const effectiveDraftViewport = localDraftState?.viewport ?? draftViewport
  const { graph, snippet } = effectiveDraftPayload
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canEditSnippet = canCreateAndModifySnippets(workspacePermissionKeys)
  const canSave = canEditSnippet && currentCanvasNodeCount > 0
  const { doSyncWorkflowDraft: syncWorkflowDraft, syncWorkflowDraftWhenPageClose } =
    useNodesSyncDraft(snippetId)
  const workflowStore = useWorkflowStore()
  const { handleRefreshWorkflowDraft } = useSnippetRefreshDraft(snippetId)
  const {
    handleBackupDraft,
    handleLoadBackupDraft,
    handleRestoreFromPublishedWorkflow,
    handleRun,
    handleStopRun,
  } = useSnippetRun()
  const fileSettings = useFileSettings()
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
  const workflowAvailableNodesMetaData = useWorkflowNodeCatalog()
  const availableNodesMetaData = useMemo(() => {
    const nodes = workflowAvailableNodesMetaData.nodes.filter(
      (node) => !unsupportedSnippetBlockTypes.has(node.metaData.type),
    )

    if (!workflowAvailableNodesMetaData.nodesMap) return { nodes }

    const {
      [BlockEnum.HumanInput]: _humanInput,
      [BlockEnum.HumanInputV2]: _humanInputV2,
      [BlockEnum.End]: _end,
      [BlockEnum.KnowledgeRetrieval]: _knowledgeRetrieval,
      [BlockEnum.KnowledgeRetrievalV2]: _knowledgeRetrievalV2,
      ...nodesMap
    } = workflowAvailableNodesMetaData.nodesMap

    return {
      nodes,
      nodesMap,
    }
  }, [workflowAvailableNodesMetaData])
  const { reset, setNavigationState } = useSnippetDetailStore(
    useShallow((state) => ({
      reset: state.reset,
      setNavigationState: state.setNavigationState,
    })),
  )
  const { hydrateDraft, setInputFields } = useSnippetDraftStore(
    useShallow((state) => ({
      hydrateDraft: state.hydrateDraft,
      setInputFields: state.setInputFields,
    })),
  )
  const { fields, handleFieldsChange: handleSnippetFieldsChange } = useSnippetInputFieldActions({
    canEdit: canEditSnippet,
    snippetId,
  })
  const { handleExportDSL } = useSnippetDSL({ snippetId, snippetName: snippet.name })
  const isExportingDraftRef = useRef(false)
  const handleExportVersion = useCallback(
    (workflowId: string) => {
      void handleExportDSL(false, workflowId)
    },
    [handleExportDSL],
  )
  const { handleStartWorkflowRun, handleWorkflowStartRunInWorkflow } = useSnippetStartRun({
    handleRun,
  })
  useEffect(() => {
    reset()

    return () => reset()
  }, [reset, snippetId])

  useLayoutEffect(() => {
    hydrateDraft({
      snippetId,
      inputFields: effectiveDraftPayload.inputFields,
    })
  }, [effectiveDraftPayload.inputFields, hydrateDraft, snippetId])

  useEffect(() => {
    workflowStore.setState({ canvasReadOnly: !canEditSnippet })

    return () => {
      workflowStore.setState({ canvasReadOnly: false })
    }
  }, [canEditSnippet, workflowStore])

  useEffect(() => {
    workflowStore.temporal.getState().pause()
    workflowStore.getState().setWorkflowHistory({
      nodes: effectiveDraftNodes,
      edges: effectiveDraftEdges,
      workflowHistoryEvent: undefined,
      workflowHistoryEventMeta: undefined,
    })
    workflowStore.temporal.getState().clear()
    workflowStore.temporal.getState().resume()
  }, [effectiveDraftEdges, effectiveDraftNodes, workflowStore])

  const doSyncWorkflowDraft = useCallback(
    (...args: Parameters<typeof syncWorkflowDraft>) => {
      if (!canEditSnippet) return Promise.resolve()

      return syncWorkflowDraft(...args)
    },
    [canEditSnippet, syncWorkflowDraft],
  )

  const handleExportDraft = useCallback(() => {
    if (!canEditSnippet || isExportingDraftRef.current) return

    isExportingDraftRef.current = true
    void (async () => {
      try {
        let syncFailed = false
        await doSyncWorkflowDraft(undefined, {
          onError: () => {
            syncFailed = true
          },
        })
        if (syncFailed) return
        await handleExportDSL(false)
      } finally {
        isExportingDraftRef.current = false
      }
    })()
  }, [canEditSnippet, doSyncWorkflowDraft, handleExportDSL])

  const handleSyncWorkflowDraftWhenPageClose = useCallback(() => {
    if (!canEditSnippet) return

    syncWorkflowDraftWhenPageClose()
  }, [canEditSnippet, syncWorkflowDraftWhenPageClose])

  const handleFieldsChange = useCallback(
    (nextFields: InputVar[]) => {
      handleSnippetFieldsChange(nextFields)
    },
    [handleSnippetFieldsChange],
  )

  useEffect(() => {
    setNavigationState({
      snippetId,
      snippet,
      readonly: !canEditSnippet,
      onFieldsChange: handleFieldsChange,
    })
  }, [canEditSnippet, handleFieldsChange, setNavigationState, snippet, snippetId])

  const updateLocalDraftFromSyncPayload = useCallback(
    (syncedDraftPayload?: Omit<SnippetDraftSyncPayload, 'hash'> | void) => {
      const graph = syncedDraftPayload?.graph
      if (!graph || typeof graph !== 'object') return

      const graphRecord = graph
      const draftGraph: SnippetCanvasData = {
        nodes: Array.isArray(graphRecord.nodes)
          ? (graphRecord.nodes as SnippetCanvasData['nodes'])
          : [],
        edges: Array.isArray(graphRecord.edges)
          ? (graphRecord.edges as SnippetCanvasData['edges'])
          : [],
        viewport:
          graphRecord.viewport && typeof graphRecord.viewport === 'object'
            ? (graphRecord.viewport as SnippetCanvasData['viewport'])
            : { x: 0, y: 0, zoom: 1 },
      }
      const inputFields = Array.isArray(syncedDraftPayload.input_fields)
        ? (syncedDraftPayload.input_fields as InputVar[])
        : fields

      setLocalDraftState({
        payload: {
          ...draftPayload,
          graph: draftGraph,
          inputFields,
        },
        nodes: initialNodes(draftGraph.nodes, draftGraph.edges),
        edges: initialEdges(draftGraph.edges, draftGraph.nodes),
        viewport: draftGraph.viewport,
      })
      setInputFields(inputFields)
    },
    [draftPayload, fields, setInputFields],
  )

  const hooksStore = useMemo(() => {
    return {
      doSyncWorkflowDraft,
      syncWorkflowDraftWhenPageClose: handleSyncWorkflowDraftWhenPageClose,
      handleRefreshWorkflowDraft,
      handleBackupDraft,
      handleLoadBackupDraft,
      handleRestoreFromPublishedWorkflow,
      handleRun,
      handleStopRun,
      handleStartWorkflowRun,
      handleWorkflowStartRunInWorkflow,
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
        canEdit: canEditSnippet,
        canRun: true,
        canImportExportDSL: canEditSnippet,
        canReleaseAndVersion: canEditSnippet,
      },
      fileSettings,
    }
  }, [
    appendNodeInspectVars,
    availableNodesMetaData,
    canEditSnippet,
    fileSettings,
    deleteAllInspectorVars,
    deleteInspectVar,
    deleteNodeInspectorVars,
    doSyncWorkflowDraft,
    editInspectVarValue,
    fetchInspectVarValue,
    fetchInspectVars,
    handleBackupDraft,
    handleSyncWorkflowDraftWhenPageClose,
    handleRefreshWorkflowDraft,
    handleLoadBackupDraft,
    handleRestoreFromPublishedWorkflow,
    handleRun,
    handleStartWorkflowRun,
    handleStopRun,
    handleWorkflowStartRunInWorkflow,
    hasNodeInspectVars,
    hasSetInspectVar,
    invalidateConversationVarValues,
    invalidateSysVarValues,
    isInspectVarEdited,
    renameInspectVarName,
    resetConversationVar,
    resetToLastRunVar,
  ])

  return (
    <div className="relative flex h-full min-h-0 min-w-0">
      <div className="relative min-h-0 min-w-0 grow">
        <WorkflowWithInnerContext
          key={`${snippetId}-draft`}
          nodes={effectiveDraftNodes}
          edges={effectiveDraftEdges}
          viewport={effectiveDraftViewport ?? graph.viewport}
          hooksStore={hooksStore as unknown as Partial<HooksStoreShape>}
          onExportDSL={canEditSnippet ? handleExportDraft : undefined}
          sidePanel={
            <SnippetWorkflowPanel
              fields={fields}
              onExportDSL={canEditSnippet ? handleExportVersion : undefined}
            />
          }
        >
          <SnippetMainContent
            snippetId={snippetId}
            canSave={canSave}
            canEdit={canEditSnippet}
            onBeforePublish={() => doSyncWorkflowDraft(true)}
            onSaved={updateLocalDraftFromSyncPayload}
          />
        </WorkflowWithInnerContext>
      </div>
    </div>
  )
}

export default SnippetMain
