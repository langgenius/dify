'use client'
import type { WorkflowVariableBlockType } from '@/app/components/base/prompt-editor/types'
import { memo } from 'react'
import PromptEditor from '@/app/components/base/prompt-editor'

type Props = {
  value: string
  workflowVariableBlock: WorkflowVariableBlockType
}

const PromptRes = ({ value, workflowVariableBlock }: Props) => {
  return (
    <PromptEditor
      key={value}
      value={value}
      editable={false}
      className="h-full bg-transparent pt-0"
      workflowVariableBlock={workflowVariableBlock}
    />
  )
}
export default memo(PromptRes)
