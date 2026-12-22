'use client'
import type { FormInputItem } from '../types'
import { memo } from 'react'
import InputField from '@/app/components/base/prompt-editor/plugins/hitl-input-block/input-field'

type Props = {
  nodeId: string
  unavailableVariableNames?: string[]
  onSave: (newPayload: FormInputItem) => void
  onCancel: () => void
}

const AddInputField = ({ nodeId, unavailableVariableNames, onSave, onCancel }: Props) => {
  return (
    <InputField
      nodeId={nodeId}
      isEdit={false}
      unavailableVariableNames={unavailableVariableNames}
      onChange={onSave}
      onCancel={onCancel}
    />
  )
}
export default memo(AddInputField)
