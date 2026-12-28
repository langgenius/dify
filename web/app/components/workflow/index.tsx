import type { Viewport } from 'reactflow'
import type { CursorPosition, OnlineUser } from './collaboration/types/collaboration'
import type { Shape as HooksStoreShape } from './hooks-store/store'
import type { WorkflowDataUpdatePayload } from './hooks/use-workflow-data-update-subscription'
import type { WorkflowHistoryState } from './store/workflow/history-slice'
import type { Edge, Node } from './types'
import type { VarInInspect } from '@/types/workflow'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { isEqual } from 'es-toolkit/predicate'
import { setAutoFreeze } from 'immer'
import { useAtomValue } from 'jotai'
import {
  memo,
  Suspense,
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { useTranslation } from 'react-i18next'
import {
  Background,
  ReactFlowProvider,
  SelectionMode,
  useEdgesState,
  useNodes,
  useNodesState,
  useOnViewportChange,
  useReactFlow,
  useStoreApi,
} from 'reactflow'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useDefaultModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { IS_DEV } from '@/config'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { fetchAllInspectVars } from '@/service/workflow'
import CandidateNode from './candidate-node'
import UserCursors from './collaboration/components/user-cursors'
import { collaborationManager } from './collaboration/core/collaboration-manager'
import CommentManager from './comment-manager'
import { CommentCursor } from './comment/cursor'
import { WorkflowCommentLayer } from './comment/workflow-comment-layer'
import { CUSTOM_EDGE, CUSTOM_NODE } from './constants'
import CustomConnectionLine from './custom-connection-line'
import CustomEdge from './custom-edge'
import DatasetsDetailProvider from './datasets-detail-store/provider'
import { getEditorResourceId } from './editor-resource/resource'
import { editorResourceAtom } from './editor-resource/state'
import HelpLine from './help-line'
import { HooksStoreContextProvider } from './hooks-store/provider'
import { useCollaborativeWorkflow } from './hooks/use-collaborative-workflow'
import { useEdgesInteractions } from './hooks/use-edges-interactions'
import { useLocateNode } from './hooks/use-locate-node'
import { useNodeKeyboardInteractions } from './hooks/use-node-keyboard-interactions'
import { useNodesInteractions } from './hooks/use-nodes-interactions'
import { useNodesSyncDraft } from './hooks/use-nodes-sync-draft'
import { usePanelInteractions } from './hooks/use-panel-interactions'
import { useSelectionInteractions } from './hooks/use-selection-interactions'
import { useSetWorkflowVarsWithValue } from './hooks/use-set-workflow-vars-with-value'
import { useToolCollections } from './hooks/use-tool-collections'
import { useNodesReadOnly, useWorkflow, useWorkflowReadOnly } from './hooks/use-workflow'
import { useWorkflowControlScale } from './hooks/use-workflow-control-scale'
import { useWorkflowDataUpdateSubscription } from './hooks/use-workflow-data-update-subscription'
import { useWorkflowRefreshDraft } from './hooks/use-workflow-refresh-draft'
import { useWorkflowSearch } from './hooks/use-workflow-search'
import CustomNode from './nodes'
import useMatchSchemaType from './nodes/_base/components/variable/use-match-schema-type'
import { toNodeOutputVars } from './nodes/_base/components/variable/utils'
import CustomDataSourceEmptyNode from './nodes/data-source-empty'
import { CUSTOM_DATA_SOURCE_EMPTY_NODE } from './nodes/data-source-empty/constants'
import CustomIterationStartNode from './nodes/iteration-start'
import { CUSTOM_ITERATION_START_NODE } from './nodes/iteration-start/constants'
import CustomLoopStartNode from './nodes/loop-start'
import { CUSTOM_LOOP_START_NODE } from './nodes/loop-start/constants'
import CustomNoteNode from './note-node'
import { CUSTOM_NOTE_NODE } from './note-node/constants'
import Operator from './operator'
import Control from './operator/control'
import { WorkflowLocalStorageBridge } from './persistence/local-storage-bridge'
import PointAndTalk from './point-and-talk'
import { PointAndTalkToolbarContext } from './point-and-talk/toolbar'
import { WorkflowCanvas } from './shortcuts/workflow-canvas'
import CustomSimpleNode from './simple-node'
import { CUSTOM_SIMPLE_NODE } from './simple-node/constants'
import { useStore, useWorkflowStore } from './store/workflow'
import SyncingDataModal from './syncing-data-modal'
import { ControlMode, WorkflowRunningStatus } from './types'
import { setupScrollToNodeListener } from './utils/node-navigation'
import { getWorkflowToolCollectionNeeds } from './utils/tool-provider'
import { WorkflowContextmenu } from './workflow-contextmenu'
import 'reactflow/dist/style.css'
import './style.css'

const nodeTypes = {
  [CUSTOM_NODE]: CustomNode,
  [CUSTOM_NOTE_NODE]: CustomNoteNode,
  [CUSTOM_SIMPLE_NODE]: CustomSimpleNode,
  [CUSTOM_ITERATION_START_NODE]: CustomIterationStartNode,
  [CUSTOM_LOOP_START_NODE]: CustomLoopStartNode,
  [CUSTOM_DATA_SOURCE_EMPTY_NODE]: CustomDataSourceEmptyNode,
}
const edgeTypes = {
  [CUSTOM_EDGE]: CustomEdge,
}

export type WorkflowProps = {
  nodes: Node[]
  edges: Edge[]
  viewport?: Viewport
  children?: React.ReactNode
  sidePanel?: React.ReactNode
  onExportDSL?: () => void
  onImportDSL?: () => void
  onWorkflowDataUpdate?: (v: WorkflowDataUpdatePayload) => void
  isCollaborationEnabled?: boolean
  cursors?: Record<string, CursorPosition>
  myUserId?: string | null
  onlineUsers?: OnlineUser[]
}

export const Workflow = memo(
  ({
    nodes: originalNodes,
    edges: originalEdges,
    viewport,
    children,
    sidePanel,
    onExportDSL,
    onImportDSL,
    onWorkflowDataUpdate,
    isCollaborationEnabled = false,
    cursors,
    myUserId,
    onlineUsers,
  }: WorkflowProps) => {
    const { t } = useTranslation(['common', 'workflow', 'workflowHistory', 'workflowComments'])
    const describeRequestError = useRequestErrorDescriber()
    const workflowContainerRef = useRef<HTMLDivElement>(null)
    useWorkflowControlScale(workflowContainerRef)
    const workflowStore = useWorkflowStore()
    const reactflow = useReactFlow()
    const store = useStoreApi()
    const collaborativeWorkflow = useCollaborativeWorkflow()
    const [isMouseOverCanvas, setIsMouseOverCanvas] = useState(false)
    const [nodes, setNodes] = useNodesState(originalNodes)
    const [edges, setEdges] = useEdgesState(originalEdges)
    const controlMode = useStore((s) => s.controlMode)
    const nodeAnimation = useStore((s) => s.nodeAnimation)
    const showConfirm = useStore((s) => s.showConfirm)
    const setWorkflowCanvasWidth = useStore((s) => s.setWorkflowCanvasWidth)
    const setWorkflowCanvasHeight = useStore((s) => s.setWorkflowCanvasHeight)
    const workflowCanvasSizeRef = useRef<{ width?: number; height?: number }>({})
    const workflowCanvasResizeFrameRef = useRef<number | undefined>(undefined)
    // update workflow Canvas width and height
    useEffect(() => {
      if (workflowContainerRef.current) {
        const updateWorkflowCanvasSize = (width: number, height: number) => {
          if (
            workflowCanvasSizeRef.current.width === width &&
            workflowCanvasSizeRef.current.height === height
          )
            return

          workflowCanvasSizeRef.current = { width, height }
          if (workflowCanvasResizeFrameRef.current)
            cancelAnimationFrame(workflowCanvasResizeFrameRef.current)

          workflowCanvasResizeFrameRef.current = requestAnimationFrame(() => {
            workflowCanvasResizeFrameRef.current = undefined
            setWorkflowCanvasWidth(width)
            setWorkflowCanvasHeight(height)
          })
        }

        const resizeContainerObserver = new ResizeObserver((entries) => {
          for (const entry of entries) {
            const { inlineSize, blockSize } = entry.borderBoxSize[0]!
            updateWorkflowCanvasSize(inlineSize, blockSize)
          }
        })
        resizeContainerObserver.observe(workflowContainerRef.current)
        return () => {
          if (workflowCanvasResizeFrameRef.current) {
            cancelAnimationFrame(workflowCanvasResizeFrameRef.current)
            workflowCanvasResizeFrameRef.current = undefined
          }
          resizeContainerObserver.disconnect()
        }
      }
    }, [setWorkflowCanvasHeight, setWorkflowCanvasWidth])

    const { setShowConfirm, setNodes: setNodesInStore } = workflowStore.getState()
    const currentNodes = useNodes()
    const setNodesOnlyChangeWithData = useCallback(
      (nodes: Node[]) => {
        const nodesData = nodes.map((node) => ({
          id: node.id,
          data: node.data,
        }))
        const oldData = workflowStore.getState().nodes.map((node) => ({
          id: node.id,
          data: node.data,
        }))
        if (!isEqual(oldData, nodesData)) setNodesInStore(nodes)
      },
      [setNodesInStore, workflowStore],
    )
    useEffect(() => {
      setNodesOnlyChangeWithData(currentNodes as Node[])
    }, [currentNodes, setNodesOnlyChangeWithData])
    useEffect(() => {
      return collaborationManager.onGraphImport(
        ({ nodes: importedNodes, edges: importedEdges }) => {
          if (!isEqual(nodes, importedNodes)) {
            setNodes(importedNodes)
            collaborativeWorkflow.setNodes(importedNodes, false)
          }
          if (!isEqual(edges, importedEdges)) {
            setEdges(importedEdges)
            collaborativeWorkflow.setEdges(importedEdges, false)
          }
        },
      )
    }, [collaborativeWorkflow, edges, nodes, setEdges, setNodes])

    useEffect(() => {
      return collaborationManager.onHistoryAction(() => {
        toast.info(t(($) => $['collaboration.historyAction.generic'], { ns: 'workflow' }))
      })
    }, [t])

    useEffect(() => {
      return collaborationManager.onRestoreIntent((data) => {
        toast.info(
          t(($) => $['versionHistory.action.restoreInProgress'], {
            ns: 'workflowHistory',
            userName: data.initiatorName,
            versionName: data.versionName || data.versionId,
          }),
        )
      })
    }, [t])

    const { handleSyncWorkflowDraft, syncWorkflowDraftWhenPageClose } = useNodesSyncDraft()
    const { workflowReadOnly } = useWorkflowReadOnly()
    const { nodesReadOnly } = useNodesReadOnly()
    const pendingComment = useStore((s) => s.pendingComment)
    const showUserCursors = useStore((s) => s.showUserCursors)
    const isCommentPreviewHovering = useStore((s) => s.isCommentPreviewHovering)
    const isCommentPlacing = useStore((s) => s.isCommentPlacing)
    const isCommentInputActive = Boolean(pendingComment) || isCommentPlacing

    useWorkflowDataUpdateSubscription({
      setNodes,
      setEdges,
      onWorkflowDataUpdate,
    })

    useEffect(() => {
      setAutoFreeze(false)

      return () => {
        setAutoFreeze(true)
      }
    }, [])

    const syncWorkflowDraftOnUnmount = useEffectEvent(() => {
      workflowStore.getState().flushPendingPrompts()
      const { debouncedSyncWorkflowDraft, isWorkflowDataLoaded } = workflowStore.getState()
      if (!isWorkflowDataLoaded) return

      debouncedSyncWorkflowDraft.cancel?.()

      if (isCollaborationEnabled && collaborationManager.canUseLocalDraftFallback()) {
        syncWorkflowDraftWhenPageClose()
        return
      }

      if (isCollaborationEnabled && !collaborationManager.canFlushGraphOnPageClose()) return

      handleSyncWorkflowDraft(true, true, {
        onError: (error) => {
          // The user has left the editor, so the title says what failed.
          toast.error(
            t(($) => $['common.draftSaveFailed'], { ns: 'workflow' }),
            { description: error ? describeRequestError(error) : undefined, timeout: 0 },
          )
        },
      })
    })
    useEffect(() => {
      return () => {
        syncWorkflowDraftOnUnmount()
      }
    }, [])

    const { handleRefreshWorkflowDraft } = useWorkflowRefreshDraft()
    const handleSyncWorkflowDraftWhenPageClose = useCallback(() => {
      if (document.visibilityState === 'hidden') {
        workflowStore.getState().flushPendingPrompts()
        // Update the local guard synchronously. Waiting for the server's leader
        // status would leave a window where this hidden tab saves a stale canvas.
        collaborationManager.emitGraphViewState(false)
        syncWorkflowDraftWhenPageClose()
        return
      }

      if (document.visibilityState === 'visible') {
        collaborationManager.emitGraphViewState(true)
        const { isListening, workflowRunningData } = workflowStore.getState()
        const status = workflowRunningData?.result?.status
        // Avoid resetting UI state when user comes back while a run is active or listening for triggers
        if (isListening || status === WorkflowRunningStatus.Running) return

        // While this tab was hidden the canvas was frozen (rAF paused), but the CRDT doc kept
        // receiving remote edits. Restore from the CRDT instead of the DB draft — the DB may
        // hold the stale snapshot this very tab saved while hidden, and re-importing it would
        // broadcast a rollback to everyone. A trusted CRDT remains authoritative when empty.
        const collaborationConnected = collaborationManager.isConnected()
        if (collaborationConnected && !collaborationManager.canRestoreGraphFromCrdt()) return

        if (collaborationConnected) {
          collaborationManager.refreshGraphSynchronously()
          setTimeout(() => handleRefreshWorkflowDraft(true), 500)
        } else {
          setTimeout(() => handleRefreshWorkflowDraft(), 500)
        }
      }
    }, [syncWorkflowDraftWhenPageClose, handleRefreshWorkflowDraft, workflowStore])

    // Also add beforeunload handler as additional safety net for tab close
    const handleBeforeUnload = useCallback(() => {
      workflowStore.getState().flushPendingPrompts()
      if (collaborationManager.canRestoreGraphFromCrdt())
        collaborationManager.refreshGraphSynchronously()
      syncWorkflowDraftWhenPageClose()
    }, [syncWorkflowDraftWhenPageClose, workflowStore])

    useEffect(() => {
      document.addEventListener('visibilitychange', handleSyncWorkflowDraftWhenPageClose, true)
      window.addEventListener('beforeunload', handleBeforeUnload)

      return () => {
        document.removeEventListener('visibilitychange', handleSyncWorkflowDraftWhenPageClose, true)
        window.removeEventListener('beforeunload', handleBeforeUnload)
      }
    }, [handleSyncWorkflowDraftWhenPageClose, handleBeforeUnload])

    const handleMouseMove = useEffectEvent((e: MouseEvent) => {
      const containerClientRect = workflowContainerRef.current?.getBoundingClientRect()

      if (containerClientRect) {
        workflowStore.setState({
          mousePosition: {
            pageX: e.clientX,
            pageY: e.clientY,
            elementX: e.clientX - containerClientRect.left,
            elementY: e.clientY - containerClientRect.top,
          },
        })
        const target = e.target as HTMLElement
        const onPane = !!target?.closest('.react-flow__pane')
        setIsMouseOverCanvas(onPane)
      }
    })

    useEffect(() => {
      const onMouseMove = (e: MouseEvent) => handleMouseMove(e)
      window.addEventListener('mousemove', onMouseMove, { passive: true })
      return () => {
        window.removeEventListener('mousemove', onMouseMove)
      }
    }, [])

    // Prevent browser zoom interactions from hijacking gestures meant for the workflow canvas
    useEffect(() => {
      const preventBrowserZoom = (event: WheelEvent) => {
        if (!isCommentPreviewHovering && !isCommentInputActive) return

        if (event.ctrlKey || event.metaKey) event.preventDefault()
      }

      const preventGestureZoom = (event: Event) => {
        if (!isCommentPreviewHovering && !isCommentInputActive) return

        event.preventDefault()
      }

      window.addEventListener('wheel', preventBrowserZoom, { passive: false })
      const gestureEvents: Array<'gesturestart' | 'gesturechange' | 'gestureend'> = [
        'gesturestart',
        'gesturechange',
        'gestureend',
      ]
      gestureEvents.forEach((eventName) => {
        window.addEventListener(eventName, preventGestureZoom, { passive: false })
      })

      return () => {
        window.removeEventListener('wheel', preventBrowserZoom)
        gestureEvents.forEach((eventName) => {
          window.removeEventListener(eventName, preventGestureZoom)
        })
      }
    }, [isCommentPreviewHovering, isCommentInputActive])

    const {
      handleNodeDragStart,
      handleNodeDrag,
      handleNodeDragStop,
      handleNodeEnter,
      handleNodeLeave,
      handleNodeClick,
      handleNodeSelect,
      handleNodeConnect,
      handleNodeConnectStart,
      handleNodeConnectEnd,
      handleNodeContextMenu,
      handleHistoryBack,
      handleHistoryForward,
    } = useNodesInteractions()
    const handleNodeKeyDown = useNodeKeyboardInteractions(handleNodeSelect)
    const { handleEdgeEnter, handleEdgeLeave, handleEdgesChange, handleEdgeContextMenu } =
      useEdgesInteractions()
    const {
      handleSelectionStart,
      handleSelectionChange,
      handleSelectionDrag,
      handleSelectionContextMenu,
    } = useSelectionInteractions()
    const { handlePaneContextMenu } = usePanelInteractions()
    const { isValidConnection } = useWorkflow()

    useOnViewportChange({
      onEnd: () => {
        handleSyncWorkflowDraft()
      },
    })

    // Initialize workflow node search functionality
    useWorkflowSearch()

    // Locate a node by ID from URL query parameter `node_id`
    useLocateNode(nodes)

    // Set up scroll to node event listener using the utility function
    useEffect(() => {
      return setupScrollToNodeListener(currentNodes, reactflow)
    }, [currentNodes, reactflow])

    const { schemaTypeDefinitions } = useMatchSchemaType()
    const { fetchInspectVars } = useSetWorkflowVarsWithValue()
    const dataSourceList = useStore((s) => s.dataSourceList)
    // buildInTools, customTools, workflowTools, mcpTools, dataSourceList
    const resource = useAtomValue(editorResourceAtom)
    const { data: pointAndTalkEnabled = false } = useQuery(
      consoleQuery.features.get.queryOptions({
        select: (features) => features.workflow_point_and_talk_enabled === true,
      }),
    )
    const [pointAndTalkApp, setPointAndTalkApp] = useState<string>()
    const showPointAndTalk = resource.kind === 'app' && pointAndTalkEnabled
    const canUsePointAndTalk =
      showPointAndTalk && !nodesReadOnly && !workflowReadOnly && controlMode !== ControlMode.Comment
    const { data: speechModel } = useDefaultModel(ModelTypeEnum.speech2text, {
      enabled: canUsePointAndTalk,
    })
    const pointAndTalkActive = canUsePointAndTalk && pointAndTalkApp === resource.appId
    const inspectToolNeeds = getWorkflowToolCollectionNeeds(currentNodes)
    const inspectToolCollections = useToolCollections(inspectToolNeeds)
    const buildInTools = inspectToolNeeds.buildIn ? inspectToolCollections.buildInTools : undefined
    const customTools = inspectToolNeeds.custom ? inspectToolCollections.customTools : undefined
    const workflowTools = inspectToolNeeds.workflow
      ? inspectToolCollections.workflowTools
      : undefined
    const mcpTools = inspectToolNeeds.mcp ? inspectToolCollections.mcpTools : undefined
    const pointAndTalkCollections = useToolCollections({
      buildIn: pointAndTalkActive,
      custom: pointAndTalkActive,
      workflow: pointAndTalkActive,
      mcp: pointAndTalkActive,
    })
    const triggerRef = useRef<HTMLButtonElement>(null)
    const closePointAndTalk = useCallback(() => setPointAndTalkApp(undefined), [])
    const pointAndTalkToolbar = showPointAndTalk
      ? {
          triggerRef,
          active: pointAndTalkActive,
          disabled: !canUsePointAndTalk,
          open: () => setPointAndTalkApp(resource.appId),
        }
      : null
    const pointAndTalkTools = [
      ...(pointAndTalkCollections.buildInTools ?? []),
      ...(pointAndTalkCollections.customTools ?? []),
      ...(pointAndTalkCollections.workflowTools ?? []),
      ...(pointAndTalkCollections.mcpTools ?? []),
    ]
    const wasActiveRef = useRef(false)
    useLayoutEffect(() => {
      if (wasActiveRef.current && !pointAndTalkActive) {
        closePointAndTalk()
        triggerRef.current?.focus({ preventScroll: true })
      }
      wasActiveRef.current = pointAndTalkActive
    }, [pointAndTalkActive, closePointAndTalk])
    const [isLoadedVars, setIsLoadedVars] = useState(false)
    const [vars, setVars] = useState<VarInInspect[]>([])
    const hydratedVarsRef = useRef<VarInInspect[] | null>(null)
    useEffect(() => {
      ;(async () => {
        if (!getEditorResourceId(resource)) return
        try {
          const data = await fetchAllInspectVars(resource)
          setVars(data)
          setIsLoadedVars(true)
        } catch (error) {
          reportRequestError(error)
        }
      })()
    }, [resource])
    const hydrateInitialInspectVars = useEffectEvent((initialVars: VarInInspect[]) => {
      if (!schemaTypeDefinitions) return
      void fetchInspectVars({
        passInVars: true,
        vars: initialVars,
        passedInAllPluginInfoList: {
          buildInTools: buildInTools || [],
          customTools: customTools || [],
          workflowTools: workflowTools || [],
          mcpTools: mcpTools || [],
          dataSourceList: dataSourceList ?? [],
        },
        passedInSchemaTypeDefinitions: schemaTypeDefinitions,
      })
    })
    useEffect(() => {
      if (!schemaTypeDefinitions || !isLoadedVars) return
      if (hydratedVarsRef.current === vars) return
      hydratedVarsRef.current = vars
      hydrateInitialInspectVars(vars)
    }, [schemaTypeDefinitions, isLoadedVars, vars])
    useEffect(() => {
      if (!schemaTypeDefinitions || !isLoadedVars || hydratedVarsRef.current !== vars) return
      const { nodesWithInspectVars, setNodesWithInspectVars } = workflowStore.getState()
      if (nodesWithInspectVars.length === 0) return

      const nodeArr = store.getState().getNodes()
      const allNodesOutputVars = toNodeOutputVars(
        nodeArr,
        false,
        () => true,
        [],
        [],
        [],
        {
          buildInTools: buildInTools || [],
          customTools: customTools || [],
          workflowTools: workflowTools || [],
          mcpTools: mcpTools || [],
          dataSourceList: dataSourceList ?? [],
        },
        schemaTypeDefinitions,
      )

      let hasChanges = false
      const nextNodes = nodesWithInspectVars.map((nodeWithVar) => {
        const nodeVar = allNodesOutputVars.find((item) => item.nodeId === nodeWithVar.nodeId)
        let nodeChanged = false
        const nextVars = nodeWithVar.vars.map((item) => {
          const schemaType = nodeVar
            ? nodeVar.vars.find((v) => v.variable === item.name)?.schemaType
            : ''
          if (item.schemaType === schemaType) return item
          nodeChanged = true
          return {
            ...item,
            schemaType,
          }
        })
        if (!nodeChanged) return nodeWithVar
        hasChanges = true
        return {
          ...nodeWithVar,
          vars: nextVars,
        }
      })

      if (hasChanges) setNodesWithInspectVars(nextNodes)
    }, [
      schemaTypeDefinitions,
      isLoadedVars,
      vars,
      customTools,
      buildInTools,
      workflowTools,
      mcpTools,
      dataSourceList,
      workflowStore,
      store,
    ])

    if (IS_DEV) {
      store.getState().onError = (code, message) => {
        if (code === '002') return
        console.warn(message)
      }
    }

    return (
      <div
        id="workflow-container"
        className={cn(
          'relative isolate h-full w-full min-w-(--workflow-min-width,60rem) overflow-hidden',
          workflowReadOnly && 'workflow-panel-animation',
          nodeAnimation && 'workflow-node-animation',
        )}
        ref={workflowContainerRef}
      >
        <WorkflowContextmenu onExportDSL={onExportDSL} onImportDSL={onImportDSL}>
          <WorkflowCanvas
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            nodes={nodes}
            edges={edges}
            onKeyDownCapture={handleNodeKeyDown}
            className={controlMode === ControlMode.Comment ? 'comment-mode-flow' : ''}
            onNodeDragStart={handleNodeDragStart}
            onNodeDrag={handleNodeDrag}
            onNodeDragStop={handleNodeDragStop}
            onNodeMouseEnter={handleNodeEnter}
            onNodeMouseLeave={handleNodeLeave}
            onNodeClick={handleNodeClick}
            onNodeContextMenu={handleNodeContextMenu}
            onConnect={handleNodeConnect}
            onConnectStart={handleNodeConnectStart}
            onConnectEnd={handleNodeConnectEnd}
            onEdgeMouseEnter={handleEdgeEnter}
            onEdgeMouseLeave={handleEdgeLeave}
            onEdgesChange={handleEdgesChange}
            onEdgeContextMenu={handleEdgeContextMenu}
            onSelectionStart={handleSelectionStart}
            onSelectionChange={handleSelectionChange}
            onSelectionDrag={handleSelectionDrag}
            onPaneContextMenu={handlePaneContextMenu}
            onSelectionContextMenu={handleSelectionContextMenu}
            connectionLineComponent={CustomConnectionLine}
            defaultViewport={viewport}
            fitView={!viewport}
            multiSelectionKeyCode={null}
            deleteKeyCode={null}
            nodesDraggable={!nodesReadOnly && controlMode !== ControlMode.Comment}
            nodesConnectable={!nodesReadOnly}
            nodesFocusable={!nodesReadOnly}
            edgesFocusable={!nodesReadOnly}
            panOnDrag={controlMode === ControlMode.Hand || [1]}
            zoomOnDoubleClick={true}
            isValidConnection={isValidConnection}
            selectionKeyCode={null}
            selectionMode={SelectionMode.Partial}
            selectionOnDrag={controlMode === ControlMode.Pointer && !workflowReadOnly}
            minZoom={0.25}
          >
            <Background
              gap={[14, 14]}
              size={2}
              className="bg-workflow-canvas-workflow-bg"
              color="var(--color-workflow-canvas-workflow-dot-color)"
            />
            {showUserCursors && cursors && (
              <UserCursors
                cursors={cursors}
                myUserId={myUserId || null}
                onlineUsers={onlineUsers || []}
              />
            )}
          </WorkflowCanvas>
        </WorkflowContextmenu>
        <HelpLine />
        <CandidateNode />
        <CommentManager />
        {/* Comments use canvas coordinates and only their visible controls receive clicks. */}
        <div className="absolute inset-x-0 top-0 isolate h-0">
          {controlMode === ControlMode.Comment && isMouseOverCanvas && <CommentCursor />}
          <WorkflowCommentLayer />
        </div>
        <div
          inert={pointAndTalkActive}
          className="workflow-editor-controls pointer-events-none absolute inset-0 isolate"
        >
          <div className="isolate flex w-12 items-center-safe justify-center p-1 ps-2 [grid-area:toolbar]">
            <PointAndTalkToolbarContext value={pointAndTalkToolbar}>
              <Control />
            </PointAndTalkToolbarContext>
          </div>
          <div className="@container/variable-inspect isolate min-w-100 [grid-area:bottom]">
            <Operator handleRedo={handleHistoryForward} handleUndo={handleHistoryBack} />
          </div>
          {sidePanel ? (
            <div className="isolate mt-14 mb-1 flex min-h-0 [grid-area:side-panel]">
              {sidePanel}
            </div>
          ) : null}
        </div>
        {children}
        {pointAndTalkActive && (
          <PointAndTalk
            appId={resource.appId}
            voiceEnabled={!!speechModel?.model}
            tools={pointAndTalkTools}
            close={closePointAndTalk}
          />
        )}
        <AlertDialog
          open={!!showConfirm}
          onOpenChange={(open) => {
            if (!open) {
              showConfirm?.onCancel?.()
              setShowConfirm(undefined)
            }
          }}
        >
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>{showConfirm?.title}</AlertDialogTitle>
              {showConfirm?.desc && (
                <AlertDialogDescription>{showConfirm.desc}</AlertDialogDescription>
              )}
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton onClick={showConfirm?.onConfirm}>
                {t(($) => $['operation.confirm'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        <SyncingDataModal />
      </div>
    )
  },
)

type WorkflowWithInnerContextProps = WorkflowProps & {
  hooksStore?: Partial<HooksStoreShape>
  cursors?: Record<string, CursorPosition>
  myUserId?: string | null
  onlineUsers?: OnlineUser[]
}
export const WorkflowWithInnerContext = ({
  hooksStore,
  cursors,
  myUserId,
  onlineUsers,
  ...restProps
}: WorkflowWithInnerContextProps) => {
  return (
    <HooksStoreContextProvider {...hooksStore}>
      <Workflow {...restProps} cursors={cursors} myUserId={myUserId} onlineUsers={onlineUsers} />
    </HooksStoreContextProvider>
  )
}

type WorkflowWithDefaultContextProps = Pick<WorkflowProps, 'edges' | 'nodes'> & {
  children: React.ReactNode
}

const WorkflowHistoryStoreInitializer = ({
  nodes,
  edges,
  children,
}: WorkflowWithDefaultContextProps) => {
  const workflowStore = useWorkflowStore()
  const initializedWorkflowHistory = useStore((state) => state.initializedWorkflowHistory)
  const [initialWorkflowHistory] = useState<WorkflowHistoryState>(() => ({
    nodes,
    edges,
    workflowHistoryEvent: undefined,
    workflowHistoryEventMeta: undefined,
  }))

  useLayoutEffect(() => {
    const temporalStore = workflowStore.temporal.getState()
    temporalStore.pause()
    workflowStore.getState().initializeWorkflowHistory(initialWorkflowHistory)
    temporalStore.clear()
    temporalStore.resume()
  }, [initialWorkflowHistory, workflowStore])

  if (initializedWorkflowHistory !== initialWorkflowHistory) return null

  return children
}

const WorkflowWithDefaultContext = ({
  nodes,
  edges,
  children,
}: WorkflowWithDefaultContextProps) => {
  return (
    <ReactFlowProvider>
      <WorkflowHistoryStoreInitializer nodes={nodes} edges={edges}>
        <Suspense fallback={null}>
          <WorkflowLocalStorageBridge />
        </Suspense>
        <DatasetsDetailProvider nodes={nodes}>{children}</DatasetsDetailProvider>
      </WorkflowHistoryStoreInitializer>
    </ReactFlowProvider>
  )
}

export default WorkflowWithDefaultContext
