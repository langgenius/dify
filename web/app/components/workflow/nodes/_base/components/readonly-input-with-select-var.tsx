'use client'
import type { JSX } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useWorkflowGraph } from '../../../hooks/use-workflow'
import { BlockEnum } from '../../../types'
import { getNodeInfoById } from './variable/utils'
import { isSystemVar } from './variable/var-prefix'
import VariableLabelInText from './variable/variable-label/variable-label-in-text'

type Props = {
  nodeId: string
  value: string
  className?: string
}

const VAR_PLACEHOLDER = '@#!@#!'

const ReadonlyInputWithSelectVar = ({ nodeId, value, className }: Props) => {
  const { getBeforeNodesInSameBranchIncludeParent } = useWorkflowGraph()
  const availableNodes = getBeforeNodesInSameBranchIncludeParent(nodeId)
  const startNode = availableNodes.find((node) => {
    return node.data.type === BlockEnum.Start
  })

  const res = (() => {
    const vars: string[] = []
    const strWithVarPlaceholder = value.replaceAll(/\{\{#([^#]*)#\}\}/g, (_match, p1) => {
      vars.push(p1)
      return VAR_PLACEHOLDER
    })

    const html: JSX.Element[] = strWithVarPlaceholder.split(VAR_PLACEHOLDER).map((str, index) => {
      if (!vars[index])
        return (
          <span className="relative -top-0.75 leading-4" key={index}>
            {str}
          </span>
        )

      const value = vars[index].split('.')
      const isSystem = isSystemVar(value)
      const node = (isSystem ? startNode : getNodeInfoById(availableNodes, value[0]!))?.data
      const isShowAPart = value.length > 2

      return (
        <span key={index}>
          <span className="relative -top-0.75 leading-4">{str}</span>
          <VariableLabelInText
            nodeTitle={node?.title}
            nodeType={node?.type}
            notShowFullPath={isShowAPart}
            variables={value}
          />
        </span>
      )
    })
    return html
  })()

  return <div className={cn('text-xs break-all', className)}>{res}</div>
}
export default memo(ReadonlyInputWithSelectVar)
