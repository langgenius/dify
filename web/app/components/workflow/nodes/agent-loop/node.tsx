import type { AgentLoopNodeType } from './types'
import type { NodeProps } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useEffect } from 'react'
import { Background, useNodesInitialized, useViewport } from 'reactflow'
import { useNodeLoopInteractions } from '@/app/components/workflow/nodes/loop/use-interactions'
import { LoopStartNodeDumb } from '@/app/components/workflow/nodes/loop-start'

const AgentLoopNode = ({ id, data }: NodeProps<AgentLoopNodeType>) => {
  const { zoom } = useViewport()
  const nodesInitialized = useNodesInitialized()
  const { handleNodeLoopRerender } = useNodeLoopInteractions()

  useEffect(() => {
    if (nodesInitialized) handleNodeLoopRerender(id)
  }, [handleNodeLoopRerender, id, nodesInitialized])

  return (
    <div
      className={cn(
        'relative h-full min-h-22.5 w-full min-w-60 rounded-2xl bg-workflow-canvas-workflow-bg',
      )}
    >
      <Background
        id={`agent-loop-background-${id}`}
        className="z-0! rounded-2xl"
        gap={[14 / zoom, 14 / zoom]}
        size={2 / zoom}
        color="var(--color-workflow-canvas-workflow-dot-color)"
      />
      {data._isCandidate && <LoopStartNodeDumb />}
    </div>
  )
}

export default memo(AgentLoopNode)
