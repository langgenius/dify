import type { ToolNodeType } from '../nodes/tool/types'
import type { ToolIconSources } from '../utils/tool-icon-sources'
import type { SchematicCopy } from './copy'
import type { SchematicDirection, SchematicPositionedNode } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useMemo } from 'react'
import BlockIcon from '../block-icon'
import { BlockEnum as BlockType, NodeRunningStatus } from '../types'

type SchematicNodeCardProps = {
  node: SchematicPositionedNode
  direction: SchematicDirection
  blockLabel: string
  copy: SchematicCopy
  isHighlighted: boolean
  isDimmed: boolean
  isSelected: boolean
  hasIncoming: boolean
  hasOutgoing: boolean
  onHoverNode: (nodeId: string | null) => void
  onSelectNode: (node: SchematicPositionedNode) => void
  onDoubleClickNode: (node: SchematicPositionedNode) => void
}

function getInlineToolIconSources(node: SchematicPositionedNode): ToolIconSources {
  if (node.type === BlockType.Tool) {
    const toolData = node.rawData as ToolNodeType
    return {
      toolProviderType: toolData.provider_type,
      toolIcon: toolData.provider_icon,
      toolIconDark: toolData.provider_icon_dark,
    }
  }
  return {}
}

function getStatusDotClass(status?: NodeRunningStatus): string | null {
  switch (status) {
    case NodeRunningStatus.Succeeded:
      return 'bg-util-colors-green-green-500'
    case NodeRunningStatus.Failed:
      return 'bg-util-colors-red-red-500'
    case NodeRunningStatus.Exception:
      return 'bg-util-colors-warning-warning-500'
    case NodeRunningStatus.Running:
      return 'bg-util-colors-blue-brand-blue-brand-500 animate-pulse motion-reduce:animate-none'
    default:
      return null
  }
}

const SchematicNodeCard = ({
  node,
  direction,
  blockLabel,
  copy,
  isHighlighted,
  isDimmed,
  isSelected,
  hasIncoming,
  hasOutgoing,
  onHoverNode,
  onSelectNode,
  onDoubleClickNode,
}: SchematicNodeCardProps) => {
  const toolIconSources = useMemo(() => getInlineToolIconSources(node), [node])
  const statusDotClass = getStatusDotClass(node.runningStatus)

  const subtitle = node.isContainer
    ? `${node.type === BlockType.Loop ? copy.loopLabel : copy.iterationLabel} · ${copy.childNodesBadge(node.containerSummary?.childCount ?? 0)}`
    : blockLabel

  const ariaLabel = node.isContainer
    ? `${node.title} (${subtitle}) - ${copy.enterContainer}`
    : `${node.title} (${blockLabel})`

  const isLR = direction === 'LR'

  return (
    <div
      data-schematic-node={node.id}
      data-schematic-col={node.col}
      data-schematic-row={node.row}
      className="absolute"
      style={{
        left: node.x,
        top: node.y,
        width: node.width,
        height: node.height,
        opacity: isDimmed ? 0.24 : 1,
        transition: 'opacity 140ms ease',
      }}
    >
      {/* Subtle stacked back-card cue for container nodes without breaking uniform grid footprint */}
      {node.isContainer && (
        <div
          aria-hidden="true"
          className={cn(
            'pointer-events-none absolute inset-0 translate-x-1 translate-y-1 rounded-xl border border-dashed border-util-colors-cyan-cyan-500/45 bg-workflow-block-bg/70',
            isHighlighted && 'border-state-accent-solid/65',
          )}
        />
      )}

      <button
        type="button"
        aria-label={ariaLabel}
        aria-pressed={isSelected}
        onMouseEnter={() => onHoverNode(node.id)}
        onMouseLeave={() => onHoverNode(null)}
        onFocus={() => onHoverNode(node.id)}
        onBlur={() => onHoverNode(null)}
        onClick={(event) => {
          event.stopPropagation()
          onSelectNode(node)
        }}
        onDoubleClick={(event) => {
          event.stopPropagation()
          onDoubleClickNode(node)
        }}
        className={cn(
          'group relative flex size-full items-center gap-2.5 rounded-xl border bg-workflow-block-bg px-3 text-start shadow-xs outline-state-accent-solid transition-[border-color,box-shadow,background-color] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2',
          node.isContainer
            ? 'border-util-colors-cyan-cyan-500/50 hover:border-state-accent-solid'
            : 'border-workflow-block-border hover:border-state-accent-solid/75',
          (isHighlighted || isSelected) &&
            'border-state-accent-solid bg-components-panel-bg shadow-md ring-2 ring-state-accent-solid/20',
          node.isSelectedOnCanvas &&
            !isSelected &&
            'border-components-option-card-option-selected-border',
        )}
      >
        {/* Crisp alignment port indicators */}
        {hasIncoming && (
          <span
            aria-hidden="true"
            className={cn(
              'pointer-events-none absolute size-1.5 rounded-full border border-workflow-block-bg bg-workflow-link-line-normal',
              isHighlighted && 'bg-workflow-link-line-handle',
            )}
            style={
              isLR
                ? { left: -4, top: '50%', transform: 'translateY(-50%)' }
                : { top: -4, left: '50%', transform: 'translateX(-50%)' }
            }
          />
        )}
        {hasOutgoing && (
          <span
            aria-hidden="true"
            className={cn(
              'pointer-events-none absolute size-1.5 rounded-full border border-workflow-block-bg bg-workflow-link-line-normal',
              isHighlighted && 'bg-workflow-link-line-handle',
            )}
            style={
              isLR
                ? { right: -4, top: '50%', transform: 'translateY(-50%)' }
                : { bottom: -4, left: '50%', transform: 'translateX(-50%)' }
            }
          />
        )}

        <BlockIcon type={node.type} size="md" className="shrink-0" {...toolIconSources} />

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span
              className="truncate text-[13px] leading-4.5 font-semibold text-text-primary"
              title={node.title}
            >
              {node.title}
            </span>
            {statusDotClass && (
              <span
                aria-hidden="true"
                className={cn('size-1.5 shrink-0 rounded-full', statusDotClass)}
              />
            )}
          </div>
          <div
            className={cn(
              'mt-0.5 truncate text-[11px] leading-4',
              node.isContainer ? 'font-medium text-text-accent' : 'text-text-tertiary',
            )}
            title={subtitle}
          >
            {subtitle}
          </div>
        </div>

        {node.isContainer && (
          <span
            aria-hidden="true"
            className="flex size-5 shrink-0 items-center justify-center rounded-md bg-state-accent-active text-text-accent transition-transform duration-150 group-hover:translate-x-0.5"
          >
            <span className="i-ri-arrow-right-s-line size-3.5" />
          </span>
        )}
      </button>
    </div>
  )
}

export default memo(SchematicNodeCard)
