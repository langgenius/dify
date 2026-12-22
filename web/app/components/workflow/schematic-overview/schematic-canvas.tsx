import type { BlockEnum, Edge, Node } from '../types'
import type { SchematicCopy } from './copy'
import type { SchematicLayoutResult, SchematicPositionedNode } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import BlockIcon from '../block-icon'
import MiniContainerPreview from './mini-container-preview'
import { computeConnectedPath, computeNodeNeighborSummary } from './path-highlight'
import { SchematicEdgePillsLayer, SchematicEdgeSvgLayer } from './schematic-edge-layer'
import SchematicNodeCard from './schematic-node-card'

type SchematicCanvasProps = {
  viewKey: string
  layout: SchematicLayoutResult
  rawNodes: Node[]
  rawEdges: Edge[]
  copy: SchematicCopy
  resolveBlockTitle: (type: BlockEnum) => string
  onEnterContainer: (containerId: string) => void
  onLocateNode: (nodeId: string) => void
}

type TransformState = {
  x: number
  y: number
  zoom: number
}

const MIN_ZOOM = 0.25
const MAX_ZOOM = 2
const PREVIEW_CARD_WIDTH = 288
const PREVIEW_CARD_HEIGHT = 196

function clampZoom(zoom: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom))
}

function computeFitTransform(
  viewportWidth: number,
  viewportHeight: number,
  canvasWidth: number,
  canvasHeight: number,
): TransformState {
  if (viewportWidth <= 0 || viewportHeight <= 0 || canvasWidth <= 0 || canvasHeight <= 0) {
    return { x: 24, y: 24, zoom: 1 }
  }
  const padX = 56
  const padY = 64
  const availW = Math.max(120, viewportWidth - padX * 2)
  const availH = Math.max(120, viewportHeight - padY * 2)
  const zoom = clampZoom(Math.min(availW / canvasWidth, availH / canvasHeight, 1.05))
  const x = (viewportWidth - canvasWidth * zoom) / 2
  const y = Math.max(24, (viewportHeight - canvasHeight * zoom) / 2)
  return { x, y, zoom }
}

const SchematicCanvas = ({
  viewKey,
  layout,
  rawNodes,
  rawEdges,
  copy,
  resolveBlockTitle,
  onEnterContainer,
  onLocateNode,
}: SchematicCanvasProps) => {
  const viewportRef = useRef<HTMLDivElement>(null)
  const [viewportSize, setViewportSize] = useState({ width: 960, height: 600 })
  const [userTransform, setUserTransform] = useState<(TransformState & { key: string }) | null>(
    null,
  )
  const [isPanning, setIsPanning] = useState(false)
  const panOriginRef = useRef<{
    pointerId: number
    startX: number
    startY: number
    originX: number
    originY: number
  } | null>(null)

  const [hoverState, setHoverState] = useState<{
    key: string
    nodeId: string | null
    edgeId: string | null
  }>({ key: viewKey, nodeId: null, edgeId: null })
  const [selectedState, setSelectedState] = useState<{ key: string; nodeId: string | null }>({
    key: viewKey,
    nodeId: null,
  })

  const hoveredNodeId = hoverState.key === viewKey ? hoverState.nodeId : null
  const hoveredEdgeId = hoverState.key === viewKey ? hoverState.edgeId : null
  const selectedNodeId = selectedState.key === viewKey ? selectedState.nodeId : null

  useEffect(() => {
    const el = viewportRef.current
    if (!el) return

    const updateSize = () => {
      const rect = el.getBoundingClientRect()
      if (rect.width > 0 && rect.height > 0) {
        setViewportSize((prev) =>
          Math.abs(prev.width - rect.width) > 1 || Math.abs(prev.height - rect.height) > 1
            ? { width: rect.width, height: rect.height }
            : prev,
        )
      }
    }

    updateSize()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(updateSize)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const fitTransform = useMemo(
    () =>
      computeFitTransform(
        viewportSize.width,
        viewportSize.height,
        layout.metrics.canvasWidth,
        layout.metrics.canvasHeight,
      ),
    [
      viewportSize.width,
      viewportSize.height,
      layout.metrics.canvasWidth,
      layout.metrics.canvasHeight,
    ],
  )

  const transform: TransformState =
    userTransform && userTransform.key === viewKey ? userTransform : fitTransform

  const transformRef = useRef(transform)
  useEffect(() => {
    transformRef.current = transform
  }, [transform])

  useEffect(() => {
    const el = viewportRef.current
    if (!el) return

    const handleWheel = (event: WheelEvent) => {
      event.preventDefault()
      const rect = el.getBoundingClientRect()
      const cursorX = event.clientX - rect.left
      const cursorY = event.clientY - rect.top
      const current = transformRef.current
      const zoomFactor = Math.exp(-event.deltaY * 0.0015)
      const nextZoom = clampZoom(current.zoom * zoomFactor)
      const ratio = nextZoom / current.zoom

      setUserTransform({
        key: viewKey,
        zoom: nextZoom,
        x: cursorX - (cursorX - current.x) * ratio,
        y: cursorY - (cursorY - current.y) * ratio,
      })
    }

    const handlePointerDown = (event: PointerEvent) => {
      if (event.button !== 0) return
      const target = event.target as HTMLElement | null
      if (target?.closest('button, [data-schematic-edge-pill]')) return

      setSelectedState({ key: viewKey, nodeId: null })
      const current = transformRef.current
      panOriginRef.current = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        originX: current.x,
        originY: current.y,
      }
      setIsPanning(true)
      el.setPointerCapture?.(event.pointerId)
    }

    const handlePointerMove = (event: PointerEvent) => {
      const origin = panOriginRef.current
      if (!origin || origin.pointerId !== event.pointerId) return
      const dx = event.clientX - origin.startX
      const dy = event.clientY - origin.startY
      setUserTransform({
        key: viewKey,
        x: origin.originX + dx,
        y: origin.originY + dy,
        zoom: transformRef.current.zoom,
      })
    }

    const handlePointerEnd = (event: PointerEvent) => {
      if (panOriginRef.current?.pointerId === event.pointerId) {
        panOriginRef.current = null
        setIsPanning(false)
        if (el.hasPointerCapture?.(event.pointerId)) {
          el.releasePointerCapture(event.pointerId)
        }
      }
    }

    el.addEventListener('wheel', handleWheel, { passive: false })
    el.addEventListener('pointerdown', handlePointerDown)
    el.addEventListener('pointermove', handlePointerMove)
    el.addEventListener('pointerup', handlePointerEnd)
    el.addEventListener('pointercancel', handlePointerEnd)
    return () => {
      el.removeEventListener('wheel', handleWheel)
      el.removeEventListener('pointerdown', handlePointerDown)
      el.removeEventListener('pointermove', handlePointerMove)
      el.removeEventListener('pointerup', handlePointerEnd)
      el.removeEventListener('pointercancel', handlePointerEnd)
    }
  }, [viewKey])

  const handleZoomBy = useCallback(
    (deltaMultiplier: number) => {
      const current = transformRef.current
      const centerX = viewportSize.width / 2
      const centerY = viewportSize.height / 2
      const nextZoom = clampZoom(current.zoom * deltaMultiplier)
      const ratio = nextZoom / current.zoom
      setUserTransform({
        key: viewKey,
        zoom: nextZoom,
        x: centerX - (centerX - current.x) * ratio,
        y: centerY - (centerY - current.y) * ratio,
      })
    },
    [viewKey, viewportSize.width, viewportSize.height],
  )

  const handleResetZoom = useCallback(() => {
    const x = (viewportSize.width - layout.metrics.canvasWidth) / 2
    const y = Math.max(24, (viewportSize.height - layout.metrics.canvasHeight) / 2)
    setUserTransform({ key: viewKey, x, y, zoom: 1 })
  }, [
    viewKey,
    viewportSize.width,
    viewportSize.height,
    layout.metrics.canvasWidth,
    layout.metrics.canvasHeight,
  ])

  const handleFitView = useCallback(() => {
    setUserTransform(null)
  }, [])

  const handleHoverNode = useCallback(
    (nodeId: string | null) => {
      setHoverState({ key: viewKey, nodeId, edgeId: null })
    },
    [viewKey],
  )

  const handleHoverEdge = useCallback(
    (edgeId: string | null) => {
      setHoverState({ key: viewKey, nodeId: null, edgeId })
    },
    [viewKey],
  )

  const handleSelectNode = useCallback(
    (node: SchematicPositionedNode) => {
      if (node.isContainer) {
        onEnterContainer(node.id)
        return
      }
      setSelectedState((prev) =>
        prev.key === viewKey && prev.nodeId === node.id
          ? { key: viewKey, nodeId: null }
          : { key: viewKey, nodeId: node.id },
      )
    },
    [onEnterContainer, viewKey],
  )

  const handleDoubleClickNode = useCallback(
    (node: SchematicPositionedNode) => {
      if (node.isContainer) {
        onEnterContainer(node.id)
        return
      }
      onLocateNode(node.id)
    },
    [onEnterContainer, onLocateNode],
  )

  const { incomingSet, outgoingSet } = useMemo(() => {
    const incoming = new Set<string>()
    const outgoing = new Set<string>()
    for (const edge of layout.edges) {
      outgoing.add(edge.source)
      incoming.add(edge.target)
    }
    return { incomingSet: incoming, outgoingSet: outgoing }
  }, [layout.edges])

  const highlighted = useMemo(() => {
    if (hoveredEdgeId) {
      const hoveredEdge = layout.edges.find((e) => e.id === hoveredEdgeId)
      if (!hoveredEdge) return null
      return {
        nodeIds: new Set([hoveredEdge.source, hoveredEdge.target]),
        edgeIds: new Set([hoveredEdge.id]),
      }
    }
    const focusNodeId = hoveredNodeId ?? selectedNodeId
    if (!focusNodeId) return null
    return computeConnectedPath(focusNodeId, layout.edges)
  }, [hoveredEdgeId, hoveredNodeId, selectedNodeId, layout.edges])

  const hoveredContainerNode = useMemo(() => {
    if (!hoveredNodeId) return null
    const found = layout.nodes.find((n) => n.id === hoveredNodeId)
    return found?.isContainer ? found : null
  }, [hoveredNodeId, layout.nodes])

  const selectedNode = useMemo(() => {
    if (!selectedNodeId) return null
    return layout.nodes.find((n) => n.id === selectedNodeId) ?? null
  }, [selectedNodeId, layout.nodes])

  const selectedNodeNeighbors = useMemo(() => {
    if (!selectedNode) return null
    return computeNodeNeighborSummary(selectedNode.id, layout.edges)
  }, [selectedNode, layout.edges])

  const previewPosition = useMemo(() => {
    if (!hoveredContainerNode) return null
    const screenLeft = hoveredContainerNode.x * transform.zoom + transform.x
    const screenTop = hoveredContainerNode.y * transform.zoom + transform.y
    const cardW = hoveredContainerNode.width * transform.zoom
    const cardH = hoveredContainerNode.height * transform.zoom
    const gap = 14

    const fitsRight = screenLeft + cardW + gap + PREVIEW_CARD_WIDTH <= viewportSize.width - 12
    const left = fitsRight
      ? screenLeft + cardW + gap
      : Math.max(12, screenLeft - PREVIEW_CARD_WIDTH - gap)
    const idealTop = screenTop + cardH / 2 - PREVIEW_CARD_HEIGHT / 2
    const top = Math.max(12, Math.min(viewportSize.height - PREVIEW_CARD_HEIGHT - 12, idealTop))

    return { left, top }
  }, [hoveredContainerNode, transform, viewportSize.width, viewportSize.height])

  const zoomPercent = Math.round(transform.zoom * 100)

  return (
    <div
      ref={viewportRef}
      role="region"
      aria-label={copy.modalTitle}
      data-testid="schematic-canvas-viewport"
      className={cn(
        'relative min-h-0 flex-1 overflow-hidden bg-workflow-canvas-workflow-bg select-none',
        isPanning ? 'cursor-grabbing' : 'cursor-grab',
      )}
    >
      {/* Subtle architectural dot backdrop */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-45"
        style={{
          backgroundImage: 'radial-gradient(var(--color-divider-regular) 1px, transparent 1px)',
          backgroundSize: `${Math.max(12, Math.round(20 * transform.zoom))}px ${Math.max(12, Math.round(20 * transform.zoom))}px`,
          backgroundPosition: `${transform.x}px ${transform.y}px`,
        }}
      />

      {/* Transformed diagram plane */}
      <div
        className="absolute inset-s-0 top-0 origin-top-left"
        style={{
          width: layout.metrics.canvasWidth,
          height: layout.metrics.canvasHeight,
          transform: `translate(${transform.x}px, ${transform.y}px) scale(${transform.zoom})`,
        }}
      >
        <SchematicEdgeSvgLayer
          edges={layout.edges}
          metrics={layout.metrics}
          highlightedEdgeIds={highlighted?.edgeIds ?? null}
          hoveredEdgeId={hoveredEdgeId}
          disconnectedLabel={copy.disconnectedSection}
          onHoverEdge={handleHoverEdge}
        />

        {layout.nodes.map((node) => {
          const isHighlighted = highlighted ? highlighted.nodeIds.has(node.id) : false
          const isDimmed = Boolean(highlighted && !isHighlighted)
          return (
            <SchematicNodeCard
              key={node.id}
              node={node}
              direction={layout.metrics.direction}
              blockLabel={resolveBlockTitle(node.type)}
              copy={copy}
              isHighlighted={isHighlighted}
              isDimmed={isDimmed}
              isSelected={selectedNodeId === node.id}
              hasIncoming={incomingSet.has(node.id)}
              hasOutgoing={outgoingSet.has(node.id)}
              onHoverNode={handleHoverNode}
              onSelectNode={handleSelectNode}
              onDoubleClickNode={handleDoubleClickNode}
            />
          )
        })}

        <SchematicEdgePillsLayer
          edges={layout.edges}
          highlightedEdgeIds={highlighted?.edgeIds ?? null}
          hoveredEdgeId={hoveredEdgeId}
          onHoverEdge={handleHoverEdge}
          copy={copy}
        />
      </div>

      {/* Screen-space live mini-preview card on hovering a container node */}
      {hoveredContainerNode && previewPosition && (
        <div
          className="pointer-events-none absolute"
          style={{ left: previewPosition.left, top: previewPosition.top }}
        >
          <MiniContainerPreview
            containerNode={hoveredContainerNode}
            rawNodes={rawNodes}
            rawEdges={rawEdges}
            copy={copy}
            resolveBlockTitle={resolveBlockTitle}
          />
        </div>
      )}

      {/* Bottom-start inspection bar / usage hint */}
      <div className="pointer-events-none absolute inset-s-4 bottom-4 flex max-w-[calc(100%-14rem)] items-center">
        {selectedNode && selectedNodeNeighbors ? (
          <div className="pointer-events-auto flex items-center gap-2.5 rounded-xl border border-components-panel-border bg-components-panel-bg/95 px-3 py-2 shadow-lg backdrop-blur-md">
            <BlockIcon type={selectedNode.type} size="sm" className="shrink-0" />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span
                  className="max-w-44 truncate text-xs font-semibold text-text-primary"
                  title={selectedNode.title}
                >
                  {selectedNode.title}
                </span>
                <span className="text-[11px] text-text-tertiary">
                  {copy.upstreamLabel(selectedNodeNeighbors.upstreamCount)} ·{' '}
                  {copy.downstreamLabel(selectedNodeNeighbors.downstreamCount)}
                </span>
              </div>
              <div className="text-[11px] text-text-tertiary">{copy.doubleClickHint}</div>
            </div>
            <Button
              size="sm"
              variant="secondary-accent"
              onClick={() => onLocateNode(selectedNode.id)}
            >
              <span aria-hidden className="i-ri-focus-3-line size-3.5" />
              {copy.locateOnCanvas}
            </Button>
          </div>
        ) : (
          <div className="rounded-lg border border-divider-subtle bg-components-panel-bg/85 px-2.5 py-1.5 text-[11px] text-text-tertiary shadow-xs backdrop-blur-sm">
            {copy.pathLegend}
          </div>
        )}
      </div>

      {/* Bottom-end zoom & fit controls */}
      <div className="pointer-events-auto absolute inset-e-4 bottom-4 flex items-center gap-0.5 rounded-lg border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-md">
        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton
                size="md"
                aria-label={copy.zoomOut}
                disabled={transform.zoom <= MIN_ZOOM + 0.01}
                onClick={() => handleZoomBy(1 / 1.2)}
              >
                <span aria-hidden className="i-ri-zoom-out-line size-3.5" />
              </IconButton>
            }
          />
          <TooltipContent side="top">{copy.zoomOut}</TooltipContent>
        </Tooltip>

        <button
          type="button"
          onClick={handleResetZoom}
          title={copy.resetZoom}
          className="h-6 min-w-11 rounded-md px-1.5 text-center text-xs font-medium text-text-secondary tabular-nums outline-state-accent-solid hover:bg-state-base-hover hover:text-text-primary focus-visible:outline-2"
        >
          {zoomPercent}%
        </button>

        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton
                size="md"
                aria-label={copy.zoomIn}
                disabled={transform.zoom >= MAX_ZOOM - 0.01}
                onClick={() => handleZoomBy(1.2)}
              >
                <span aria-hidden className="i-ri-zoom-in-line size-3.5" />
              </IconButton>
            }
          />
          <TooltipContent side="top">{copy.zoomIn}</TooltipContent>
        </Tooltip>

        <div className="mx-0.5 h-3.5 w-px bg-divider-regular" />

        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton size="md" aria-label={copy.fitView} onClick={handleFitView}>
                <span aria-hidden className="i-ri-fullscreen-line size-3.5" />
              </IconButton>
            }
          />
          <TooltipContent side="top">{copy.fitView}</TooltipContent>
        </Tooltip>
      </div>
    </div>
  )
}

export default memo(SchematicCanvas)
