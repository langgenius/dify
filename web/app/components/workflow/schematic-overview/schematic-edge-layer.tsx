import type { SchematicCopy } from './copy'
import type { SchematicBranchKind, SchematicGridMetrics, SchematicRoutedEdge } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { NodeRunningStatus } from '../types'
import { getEdgeColor } from '../utils/edge'

type SchematicEdgeSvgLayerProps = {
  edges: SchematicRoutedEdge[]
  metrics: SchematicGridMetrics
  highlightedEdgeIds: Set<string> | null
  hoveredEdgeId: string | null
  disconnectedLabel: string
  onHoverEdge: (edgeId: string | null) => void
}

type SchematicEdgePillsLayerProps = {
  edges: SchematicRoutedEdge[]
  highlightedEdgeIds: Set<string> | null
  hoveredEdgeId: string | null
  onHoverEdge: (edgeId: string | null) => void
  copy: SchematicCopy
}

const MARKER_IDS = {
  normal: 'schematic-arrow-normal',
  active: 'schematic-arrow-active',
  failure: 'schematic-arrow-failure',
  success: 'schematic-arrow-success',
  error: 'schematic-arrow-error',
} as const

function resolveEdgeAppearance(
  edge: SchematicRoutedEdge,
  isHighlighted: boolean,
): {
  stroke: string
  markerId: string
  dashed: boolean
} {
  const isFailure = edge.branch?.kind === 'failure'
  const dashed = isFailure || Boolean(edge.isBackEdge)

  if (isFailure) {
    return {
      stroke: 'var(--color-workflow-link-line-failure-handle)',
      markerId: MARKER_IDS.failure,
      dashed,
    }
  }

  if (isHighlighted) {
    return {
      stroke: 'var(--color-workflow-link-line-handle)',
      markerId: MARKER_IDS.active,
      dashed,
    }
  }

  if (
    edge.sourceRunningStatus === NodeRunningStatus.Succeeded &&
    edge.targetRunningStatus === NodeRunningStatus.Succeeded
  ) {
    return {
      stroke: getEdgeColor(NodeRunningStatus.Succeeded),
      markerId: MARKER_IDS.success,
      dashed,
    }
  }

  if (
    edge.sourceRunningStatus === NodeRunningStatus.Failed ||
    edge.targetRunningStatus === NodeRunningStatus.Failed
  ) {
    return {
      stroke: getEdgeColor(NodeRunningStatus.Failed),
      markerId: MARKER_IDS.error,
      dashed,
    }
  }

  return {
    stroke: 'var(--color-workflow-link-line-normal)',
    markerId: MARKER_IDS.normal,
    dashed,
  }
}

export const SchematicEdgeSvgLayer = memo(
  ({
    edges,
    metrics,
    highlightedEdgeIds,
    hoveredEdgeId,
    disconnectedLabel,
    onHoverEdge,
  }: SchematicEdgeSvgLayerProps) => {
    const disconnectedSeparatorY =
      metrics.disconnectedRowStart !== null
        ? metrics.paddingY +
          metrics.disconnectedRowStart * metrics.cellHeight -
          metrics.rowGap * 0.55
        : null

    return (
      <svg
        width={metrics.canvasWidth}
        height={metrics.canvasHeight}
        viewBox={`0 0 ${metrics.canvasWidth} ${metrics.canvasHeight}`}
        className="pointer-events-none absolute inset-s-0 top-0 overflow-visible"
        aria-hidden="true"
      >
        <defs>
          <marker
            id={MARKER_IDS.normal}
            viewBox="0 0 10 10"
            refX="8.5"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="var(--color-workflow-link-line-normal)" />
          </marker>
          <marker
            id={MARKER_IDS.active}
            viewBox="0 0 10 10"
            refX="8.5"
            refY="5"
            markerWidth="6.5"
            markerHeight="6.5"
            orient="auto-start-reverse"
          >
            <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="var(--color-workflow-link-line-handle)" />
          </marker>
          <marker
            id={MARKER_IDS.failure}
            viewBox="0 0 10 10"
            refX="8.5"
            refY="5"
            markerWidth="6.5"
            markerHeight="6.5"
            orient="auto-start-reverse"
          >
            <path
              d="M 1 1.5 L 8.5 5 L 1 8.5 z"
              fill="var(--color-workflow-link-line-failure-handle)"
            />
          </marker>
          <marker
            id={MARKER_IDS.success}
            viewBox="0 0 10 10"
            refX="8.5"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path
              d="M 1 1.5 L 8.5 5 L 1 8.5 z"
              fill="var(--color-workflow-link-line-success-handle)"
            />
          </marker>
          <marker
            id={MARKER_IDS.error}
            viewBox="0 0 10 10"
            refX="8.5"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path
              d="M 1 1.5 L 8.5 5 L 1 8.5 z"
              fill="var(--color-workflow-link-line-error-handle)"
            />
          </marker>
        </defs>

        {disconnectedSeparatorY !== null && (
          <g>
            <line
              x1={metrics.paddingX}
              y1={disconnectedSeparatorY}
              x2={metrics.canvasWidth - metrics.paddingX}
              y2={disconnectedSeparatorY}
              stroke="var(--color-divider-regular)"
              strokeWidth={1}
              strokeDasharray="6 6"
            />
            <text
              x={metrics.paddingX}
              y={disconnectedSeparatorY - 8}
              fill="var(--color-text-tertiary)"
              fontSize={11}
              fontWeight={500}
            >
              {disconnectedLabel}
            </text>
          </g>
        )}

        <g>
          {[...edges]
            .sort((a, b) => {
              const aActive =
                hoveredEdgeId === a.id ||
                (highlightedEdgeIds ? highlightedEdgeIds.has(a.id) : false)
              const bActive =
                hoveredEdgeId === b.id ||
                (highlightedEdgeIds ? highlightedEdgeIds.has(b.id) : false)
              return Number(aActive) - Number(bActive)
            })
            .map((edge) => {
              const isHovered = hoveredEdgeId === edge.id
              const isHighlighted =
                isHovered || (highlightedEdgeIds ? highlightedEdgeIds.has(edge.id) : false)
              const isDimmed = Boolean(highlightedEdgeIds && !isHighlighted)
              const { stroke, markerId, dashed } = resolveEdgeAppearance(edge, isHighlighted)

              return (
                <g
                  key={edge.id}
                  style={{
                    opacity: isDimmed ? 0.18 : 1,
                    transition: 'opacity 140ms ease',
                  }}
                >
                  <path
                    d={edge.svgPath}
                    fill="none"
                    stroke="transparent"
                    strokeWidth={16}
                    className="pointer-events-auto cursor-pointer"
                    onMouseEnter={() => onHoverEdge(edge.id)}
                    onMouseLeave={() => onHoverEdge(null)}
                  />
                  <path
                    d={edge.svgPath}
                    fill="none"
                    stroke={stroke}
                    strokeWidth={isHighlighted ? 2.4 : 1.75}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeDasharray={dashed ? '6 4' : undefined}
                    markerEnd={`url(#${markerId})`}
                  />
                </g>
              )
            })}
        </g>
      </svg>
    )
  },
)

const BRANCH_PILL_STYLES: Record<SchematicBranchKind, { pill: string; badge: string }> = {
  condition: {
    pill: 'border-util-colors-cyan-cyan-500/35 bg-components-panel-bg text-text-secondary',
    badge:
      'bg-util-colors-cyan-cyan-500/15 text-util-colors-cyan-cyan-600 dark:text-util-colors-cyan-cyan-400',
  },
  else: {
    pill: 'border-divider-regular bg-components-panel-bg text-text-secondary',
    badge: 'bg-state-base-hover text-text-secondary',
  },
  classifier: {
    pill: 'border-util-colors-green-green-500/35 bg-components-panel-bg text-text-secondary',
    badge:
      'bg-util-colors-green-green-500/15 text-util-colors-green-green-600 dark:text-util-colors-green-green-400',
  },
  failure: {
    pill: 'border-util-colors-warning-warning-500/45 bg-components-panel-bg text-text-warning',
    badge: 'bg-util-colors-warning-warning-500/15 text-text-warning',
  },
  action: {
    pill: 'border-util-colors-indigo-indigo-500/35 bg-components-panel-bg text-text-secondary',
    badge:
      'bg-util-colors-indigo-indigo-500/15 text-util-colors-indigo-indigo-600 dark:text-util-colors-indigo-indigo-400',
  },
  timeout: {
    pill: 'border-util-colors-warning-warning-500/35 bg-components-panel-bg text-text-warning',
    badge: 'bg-util-colors-warning-warning-500/15 text-text-warning',
  },
  route: {
    pill: 'border-util-colors-violet-violet-500/35 bg-components-panel-bg text-text-secondary',
    badge:
      'bg-util-colors-violet-violet-500/15 text-util-colors-violet-violet-600 dark:text-util-colors-violet-violet-400',
  },
}

export const SchematicEdgePillsLayer = memo(
  ({ edges, highlightedEdgeIds, hoveredEdgeId, onHoverEdge }: SchematicEdgePillsLayerProps) => {
    const labeledEdges = edges.filter((edge) => Boolean(edge.branch))
    if (labeledEdges.length === 0) return null

    return (
      <div className="pointer-events-none absolute inset-s-0 top-0 size-full">
        {labeledEdges.map((edge) => {
          const branch = edge.branch!
          const isHovered = hoveredEdgeId === edge.id
          const isHighlighted =
            isHovered || (highlightedEdgeIds ? highlightedEdgeIds.has(edge.id) : false)
          const isDimmed = Boolean(highlightedEdgeIds && !isHighlighted)
          const styleTokens = BRANCH_PILL_STYLES[branch.kind]
          const showSeparateBadge = Boolean(branch.badge && branch.shortLabel !== branch.badge)

          return (
            <div
              key={edge.id}
              data-schematic-edge-pill={edge.id}
              className="pointer-events-auto absolute"
              style={{
                left: edge.labelPosition.x,
                top: edge.labelPosition.y,
                transform: 'translate(-50%, -50%)',
                opacity: isDimmed ? 0.2 : 1,
                zIndex: isHovered ? 20 : isHighlighted ? 10 : 2,
                transition: 'opacity 140ms ease',
              }}
              onMouseEnter={() => onHoverEdge(edge.id)}
              onMouseLeave={() => onHoverEdge(null)}
            >
              <div
                className={cn(
                  'flex max-w-36 items-center gap-1 rounded-full border py-0.5 text-[11px] leading-4 font-medium shadow-xs select-none',
                  showSeparateBadge ? 'px-1.5' : 'px-2',
                  styleTokens.pill,
                  isHighlighted && 'ring-2 ring-state-accent-solid/35',
                )}
              >
                {showSeparateBadge && (
                  <span
                    className={cn(
                      'shrink-0 rounded-full px-1 text-[10px] leading-3.5 font-semibold',
                      styleTokens.badge,
                    )}
                  >
                    {branch.badge}
                  </span>
                )}
                <span className="truncate" title={branch.details.join(' ')}>
                  {branch.shortLabel}
                </span>
              </div>

              {isHovered && branch.details.length > 0 && (
                <div
                  role="tooltip"
                  className="pointer-events-none absolute top-full left-1/2 mt-1.5 w-max max-w-72 -translate-x-1/2 rounded-lg border border-components-panel-border bg-components-panel-bg px-2.5 py-2 text-xs text-text-primary shadow-lg"
                >
                  <div className="space-y-1">
                    {branch.details.map((line) => (
                      <div key={line} className="leading-4 wrap-break-word text-text-secondary">
                        {line}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
    )
  },
)
