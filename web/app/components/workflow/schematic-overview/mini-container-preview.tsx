import type { BlockEnum, Edge, Node } from '../types'
import type { SchematicCopy } from './copy'
import type { SchematicPositionedNode } from './types'
import { memo, useMemo } from 'react'
import { BlockEnum as BlockType } from '../types'
import { projectWorkflowScope } from './graph-projection'
import { computeSchematicLayout } from './grid-layout'

type MiniContainerPreviewProps = {
  containerNode: SchematicPositionedNode
  rawNodes: Node[]
  rawEdges: Edge[]
  copy: SchematicCopy
  resolveBlockTitle: (type: BlockEnum) => string
}

const PREVIEW_SVG_WIDTH = 248
const PREVIEW_SVG_HEIGHT = 112

const MiniContainerPreview = ({
  containerNode,
  rawNodes,
  rawEdges,
  copy,
  resolveBlockTitle,
}: MiniContainerPreviewProps) => {
  const innerLayout = useMemo(() => {
    const scope = projectWorkflowScope(
      rawNodes,
      rawEdges,
      containerNode.id,
      copy,
      resolveBlockTitle,
    )
    return {
      scope,
      layout: computeSchematicLayout(scope, 'LR'),
    }
  }, [rawNodes, rawEdges, containerNode.id, copy, resolveBlockTitle])

  const { scope, layout } = innerLayout
  const containerKindLabel =
    containerNode.type === BlockType.Loop ? copy.loopLabel : copy.iterationLabel

  const viewBox = useMemo(() => {
    const { canvasWidth, canvasHeight } = layout.metrics
    return `0 0 ${Math.max(canvasWidth, 240)} ${Math.max(canvasHeight, 120)}`
  }, [layout.metrics])

  return (
    <div
      className="pointer-events-none w-72 rounded-xl border border-components-panel-border bg-components-panel-bg/95 p-3 shadow-xl backdrop-blur-md"
      role="status"
      aria-live="polite"
    >
      <div className="flex items-center justify-between gap-2 pb-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <span aria-hidden className="i-ri-stack-line size-3.5 shrink-0 text-text-accent" />
          <span
            className="truncate text-xs font-semibold text-text-primary"
            title={containerNode.title}
          >
            {containerNode.title}
          </span>
        </div>
        <span className="shrink-0 rounded-md bg-state-accent-active px-1.5 py-0.5 text-[10px] font-medium text-text-accent">
          {containerKindLabel} ·{' '}
          {copy.childNodesBadge(containerNode.containerSummary?.childCount ?? 0)}
        </span>
      </div>

      {layout.nodes.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-divider-subtle bg-workflow-canvas-workflow-bg p-1.5">
          <svg
            width={PREVIEW_SVG_WIDTH}
            height={PREVIEW_SVG_HEIGHT}
            viewBox={viewBox}
            preserveAspectRatio="xMidYMid meet"
            className="block w-full"
            aria-hidden="true"
          >
            {layout.edges.map((edge) => (
              <path
                key={edge.id}
                d={edge.svgPath}
                fill="none"
                stroke={
                  edge.branch?.kind === 'failure'
                    ? 'var(--color-workflow-link-line-failure-handle)'
                    : 'var(--color-workflow-link-line-handle)'
                }
                strokeWidth={5}
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeDasharray={edge.branch?.kind === 'failure' ? '10 8' : undefined}
                opacity={0.7}
              />
            ))}
            {layout.nodes.map((child) => (
              <g key={child.id}>
                <rect
                  x={child.x}
                  y={child.y}
                  width={child.width}
                  height={child.height}
                  rx={16}
                  fill="var(--color-workflow-block-bg)"
                  stroke={
                    child.isContainer
                      ? 'var(--color-workflow-link-line-handle)'
                      : 'var(--color-workflow-block-border)'
                  }
                  strokeWidth={4}
                />
                <text
                  x={child.x + 20}
                  y={child.y + child.height / 2 + 8}
                  fill="var(--color-text-secondary)"
                  fontSize={22}
                  fontWeight={600}
                >
                  {child.title.length > 10 ? `${child.title.slice(0, 9)}…` : child.title}
                </text>
              </g>
            ))}
          </svg>
        </div>
      ) : (
        <div className="flex h-16 items-center justify-center rounded-lg border border-dashed border-divider-regular bg-background-default-subtle text-xs text-text-tertiary">
          {copy.emptyContainerDescription}
        </div>
      )}

      {scope.nodes.length > 0 && (
        <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-text-tertiary">
          <span>
            {copy.nodesCount(scope.nodes.length)} · {copy.edgesCount(scope.edges.length)}
          </span>
          <span className="font-medium text-text-accent">{copy.clickContainerHint}</span>
        </div>
      )}
    </div>
  )
}

export default memo(MiniContainerPreview)
