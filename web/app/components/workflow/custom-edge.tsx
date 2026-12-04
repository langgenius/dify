import type { EdgeProps } from 'reactflow'
import type { Edge, OnSelectBlock } from './types'
import { intersection } from 'es-toolkit/array'
import { memo, useCallback, useMemo, useState } from 'react'
import { BaseEdge, EdgeLabelRenderer, getBezierPath, Position } from 'reactflow'
import { ErrorHandleTypeEnum } from '@/app/components/workflow/nodes/_base/components/error-handle/types'
import BlockSelector from './block-selector'
import { NESTED_ELEMENT_Z_INDEX } from './constants'
import CustomEdgeLinearGradientRender from './custom-edge-linear-gradient-render'
import { useAvailableBlocks } from './hooks/use-available-blocks'
import { useEdgeAccessibleLabel } from './hooks/use-edge-accessible-label'
import { useNodesInteractions } from './hooks/use-nodes-interactions'
import { NodeRunningStatus } from './types'
import { getEdgeColor } from './utils/edge'

const CustomEdge = ({
  id,
  data,
  source,
  sourceHandleId,
  target,
  targetHandleId,
  sourceX,
  sourceY,
  targetX,
  targetY,
  selected,
}: EdgeProps) => {
  const edgeAccessibleLabelRef = useEdgeAccessibleLabel(source, target, sourceHandleId)
  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX: sourceX - 8,
    sourceY,
    sourcePosition: Position.Right,
    targetX: targetX + 8,
    targetY,
    targetPosition: Position.Left,
    curvature: 0.16,
  })
  const [open, setOpen] = useState(false)
  const [isTriggerHovered, setIsTriggerHovered] = useState(false)
  const [isTriggerFocused, setIsTriggerFocused] = useState(false)
  const { handleNodeAdd } = useNodesInteractions()
  const { availablePrevBlocks } = useAvailableBlocks(
    (data as Edge['data'])!.targetType,
    (data as Edge['data'])?.isInIteration || (data as Edge['data'])?.isInLoop,
  )
  const { availableNextBlocks } = useAvailableBlocks(
    (data as Edge['data'])!.sourceType,
    (data as Edge['data'])?.isInIteration || (data as Edge['data'])?.isInLoop,
  )
  const { _sourceRunningStatus, _targetRunningStatus } = data
  const isTriggerVisible = !!(data?._hovering || isTriggerHovered || isTriggerFocused || open)

  const linearGradientId = useMemo(() => {
    if (
      (_sourceRunningStatus === NodeRunningStatus.Succeeded ||
        _sourceRunningStatus === NodeRunningStatus.Failed ||
        _sourceRunningStatus === NodeRunningStatus.Exception) &&
      (_targetRunningStatus === NodeRunningStatus.Succeeded ||
        _targetRunningStatus === NodeRunningStatus.Failed ||
        _targetRunningStatus === NodeRunningStatus.Exception ||
        _targetRunningStatus === NodeRunningStatus.Running)
    ) {
      return id
    }
  }, [_sourceRunningStatus, _targetRunningStatus, id])

  const handleOpenChange = useCallback((v: boolean) => {
    setOpen(v)
  }, [])

  const handleInsert = useCallback<OnSelectBlock>(
    (nodeType, pluginDefaultValue) => {
      handleNodeAdd(
        {
          nodeType,
          pluginDefaultValue,
        },
        {
          prevNodeId: source,
          prevNodeSourceHandle: sourceHandleId || 'source',
          nextNodeId: target,
          nextNodeTargetHandle: targetHandleId || 'target',
        },
      )
    },
    [handleNodeAdd, source, sourceHandleId, target, targetHandleId],
  )

  const stroke = useMemo(() => {
    if (selected) return getEdgeColor(NodeRunningStatus.Running)

    if (linearGradientId) return `url(#${linearGradientId})`

    if (data?._connectedNodeIsHovering)
      return getEdgeColor(
        NodeRunningStatus.Running,
        sourceHandleId === ErrorHandleTypeEnum.failBranch,
      )

    return getEdgeColor()
  }, [data._connectedNodeIsHovering, linearGradientId, selected, sourceHandleId])

  return (
    <>
      {linearGradientId && (
        <CustomEdgeLinearGradientRender
          id={linearGradientId}
          startColor={getEdgeColor(_sourceRunningStatus)}
          stopColor={getEdgeColor(_targetRunningStatus)}
          position={{
            x1: sourceX,
            y1: sourceY,
            x2: targetX,
            y2: targetY,
          }}
        />
      )}
      <g ref={edgeAccessibleLabelRef}>
        <BaseEdge
          id={id}
          path={edgePath}
          style={{
            stroke,
            strokeWidth: 2,
            opacity: data._dimmed ? 0.3 : data._waitingRun ? 0.7 : 1,
            strokeDasharray: data._isTemp ? '8 8' : undefined,
          }}
        />
      </g>
      <EdgeLabelRenderer>
        <div
          className="nopan nodrag transition-opacity duration-150"
          style={{
            position: 'absolute',
            transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
            pointerEvents: isTriggerVisible ? 'all' : 'none',
            opacity: isTriggerVisible ? (data._waitingRun ? 0.7 : 1) : 0,
            zIndex: data.isInIteration || data.isInLoop ? NESTED_ELEMENT_Z_INDEX : undefined,
          }}
          onMouseEnter={() => setIsTriggerHovered(true)}
          onMouseLeave={() => setIsTriggerHovered(false)}
          onFocusCapture={() => setIsTriggerFocused(true)}
          onBlurCapture={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) setIsTriggerFocused(false)
          }}
        >
          <BlockSelector
            open={open}
            onOpenChange={handleOpenChange}
            onSelect={handleInsert}
            snippetInsertPayload={{
              prevNodeId: source,
              prevNodeSourceHandle: sourceHandleId || 'source',
              nextNodeId: target,
              nextNodeTargetHandle: targetHandleId || 'target',
            }}
            availableBlocksTypes={intersection(availablePrevBlocks, availableNextBlocks)}
            triggerStyle={{ scale: 'var(--workflow-control-scale, 1)' }}
          />
        </div>
      </EdgeLabelRenderer>
    </>
  )
}

export default memo(CustomEdge)
