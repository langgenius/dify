import type { ReactFlowProps } from 'reactflow'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ReactFlow from 'reactflow'
import { consoleQuery } from '@/service/console'
import { useNodesInteractions } from '../hooks/use-nodes-interactions'
import { useNodesReadOnly } from '../hooks/use-workflow'
import { useWorkflowStore } from '../store/workflow'
import { parseWorkflowClipboardText } from '../utils/clipboard'
import { useWorkflowHotkeys } from './use-workflow-hotkeys'

const TYPING_TARGET_SELECTOR =
  'input, textarea, select, [role="combobox"], [contenteditable]:not([contenteditable="false"])'

function isTypingTarget(target: EventTarget | null) {
  const element =
    target instanceof Element ? target : target instanceof Node ? target.parentElement : null
  if (!element) return false

  return (
    (element instanceof HTMLElement && element.isContentEditable) ||
    Boolean(element.closest(TYPING_TARGET_SELECTOR))
  )
}

export function WorkflowCanvas({
  className,
  onFocus,
  onBlur,
  onPaneClick,
  onNodeClick,
  onEdgeContextMenu,
  onNodeDragStart,
  onSelectionStart,
  onMoveStart,
  onPaste,
  ...props
}: Omit<ReactFlowProps, 'panOnScroll' | 'zoomOnScroll' | 'zoomOnPinch'>) {
  const canvasRef = useRef<HTMLDivElement>(null)
  const { t } = useTranslation(['app'])
  const [canvasHasFocus, setCanvasHasFocus] = useState(false)
  const workflowStore = useWorkflowStore()
  const { getNodesReadOnly } = useNodesReadOnly()
  const { handleNodesPasteFromClipboardData } = useNodesInteractions()
  const { data: appDslVersion = '' } = useQuery(
    consoleQuery.appDslVersion.get.queryOptions({
      select: (data) => data.app_dsl_version,
    }),
  )
  useWorkflowHotkeys(canvasRef, canvasHasFocus)

  function isCanvasFocusTarget(element: EventTarget | null) {
    return (
      element instanceof HTMLElement &&
      !!canvasRef.current?.contains(element) &&
      !element.isContentEditable &&
      !['INPUT', 'TEXTAREA', 'SELECT'].includes(element.tagName)
    )
  }

  function focusCanvas() {
    canvasRef.current?.focus({ preventScroll: true })
  }

  return (
    <ReactFlow
      {...props}
      panOnScroll
      zoomOnScroll={false}
      zoomOnPinch
      ref={canvasRef}
      tabIndex={0}
      role="region"
      aria-label={t(($) => $['types.workflow'], { ns: 'app' })}
      className={cn(
        'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        className,
      )}
      onFocus={(event) => {
        setCanvasHasFocus(isCanvasFocusTarget(event.target))
        onFocus?.(event)
      }}
      onBlur={(event) => {
        setCanvasHasFocus(isCanvasFocusTarget(event.relatedTarget))
        onBlur?.(event)
      }}
      onPaneClick={(event) => {
        focusCanvas()
        onPaneClick?.(event)
      }}
      onNodeClick={(event, node) => {
        const target = event.target
        const control =
          target instanceof Element
            ? target.closest(
                'a[href], button, input, textarea, select, [contenteditable], [tabindex]',
              )
            : null
        if (
          (!control || control === event.currentTarget) &&
          event.currentTarget instanceof HTMLElement
        )
          event.currentTarget.focus({ preventScroll: true })
        onNodeClick?.(event, node)
      }}
      onEdgeContextMenu={(event, edge) => {
        // SVG edge anchors cannot be the menu primitive's HTML focus return target.
        focusCanvas()
        onEdgeContextMenu?.(event, edge)
      }}
      onNodeDragStart={(event, node, nodes) => {
        focusCanvas()
        onNodeDragStart?.(event, node, nodes)
      }}
      onSelectionStart={(event) => {
        focusCanvas()
        onSelectionStart?.(event)
      }}
      onMoveStart={(event, viewport) => {
        // Wheel navigation must not blur inputs in adjacent panels.
        if (event?.type === 'mousedown' || event?.type === 'touchstart') focusCanvas()
        onMoveStart?.(event, viewport)
      }}
      onPaste={(event) => {
        onPaste?.(event)
        if (event.defaultPrevented) return

        const { showDebugAndPreviewPanel, clipboardElements, clipboardEdges } =
          workflowStore.getState()
        if (getNodesReadOnly() || showDebugAndPreviewPanel) return

        if (
          !(event.target instanceof Node) ||
          !canvasRef.current?.contains(event.target) ||
          isTypingTarget(event.target)
        )
          return

        const text = event.clipboardData?.getData('text/plain') ?? ''
        const parsed = parseWorkflowClipboardText(text, appDslVersion)
        if (parsed.nodes.length > 0) {
          event.preventDefault()
          handleNodesPasteFromClipboardData(parsed, { syncStoreClipboard: true })
          return
        }

        const hasClipboardPayload =
          (event.clipboardData?.files.length ?? 0) > 0 ||
          (event.clipboardData?.types.length ?? 0) > 0
        if (!text && !hasClipboardPayload && clipboardElements.length > 0) {
          event.preventDefault()
          handleNodesPasteFromClipboardData({
            nodes: clipboardElements,
            edges: clipboardEdges,
            isVersionMismatch: false,
          })
        }
      }}
    />
  )
}
