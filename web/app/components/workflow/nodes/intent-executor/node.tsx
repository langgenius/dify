import type { IntentExecutorNodeType } from './types'
import type { Node, NodeProps } from '@/app/components/workflow/types'
import { memo } from 'react'
import { useNodes } from 'reactflow'
import { isSystemVar } from '@/app/components/workflow/nodes/_base/components/variable/var-prefix'
import VariableLabelInNode from '@/app/components/workflow/nodes/_base/components/variable/variable-label/variable-label-in-node'
import { BlockEnum } from '@/app/components/workflow/types'

const IntentExecutorNode = ({ data }: NodeProps<IntentExecutorNodeType>) => {
  const nodes: Node[] = useNodes()
  const isReject = data.execution_mode === 'reject_all'
  const selector = data.tool_calls_selector
  const hasSelector = Array.isArray(selector) && selector.length > 0
  const sourceNode = hasSelector
    ? isSystemVar(selector)
      ? nodes.find((n) => n.data.type === BlockEnum.Start)
      : nodes.find((n) => n.id === selector[0])
    : undefined

  return (
    <div className="mb-1 space-y-1.5 px-3 py-1">
      {hasSelector && (
        <div>
          <div className="mb-1 system-2xs-medium-uppercase text-text-tertiary">Tool Calls</div>
          <VariableLabelInNode
            variables={selector}
            nodeType={sourceNode?.data.type}
            nodeTitle={sourceNode?.data.title}
          />
        </div>
      )}
      <div className="flex items-center justify-between rounded-md bg-workflow-block-parma-bg px-2 py-1">
        <span className="system-2xs-medium-uppercase text-text-tertiary">Mode</span>
        <span className="system-xs-medium text-text-secondary">
          {isReject ? 'Record Rejection' : 'Execute Tool Calls'}
        </span>
      </div>
    </div>
  )
}

export default memo(IntentExecutorNode)
