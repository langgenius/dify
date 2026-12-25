import type { BlockEnum } from '@/app/components/workflow/types'
import { memo } from 'react'
import { VarBlockIcon } from '@/app/components/workflow/var-block-icon'

type VariableNodeLabelProps = {
  nodeType?: BlockEnum
  nodeTitle?: string
}
const VariableNodeLabel = ({ nodeType, nodeTitle }: VariableNodeLabelProps) => {
  if (!nodeType) return null

  return (
    <>
      <VarBlockIcon type={nodeType} className="shrink-0 text-text-secondary" />
      {nodeTitle && (
        <span className="max-w-15 truncate system-xs-medium text-text-secondary" title={nodeTitle}>
          {nodeTitle}
        </span>
      )}
      <span className="shrink-0 system-xs-regular text-divider-deep">/</span>
    </>
  )
}

export default memo(VariableNodeLabel)
