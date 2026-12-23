import type { FormData } from './form/types'
import type { MoreInfo } from '@/app/components/workflow/types'
import type { InputVar } from '@/models/pipeline'
import { useCallback, useMemo } from 'react'
import InputFieldForm from './form'
import { convertFormDataToINputField, convertToInputFieldFormData } from './utils'

export type InputFieldEditorProps = {
  onClose: () => void
  onSubmit: (data: InputVar, moreInfo?: MoreInfo) => void
  initialData?: InputVar
}

const InputFieldEditorPanel = ({ onClose, onSubmit, initialData }: InputFieldEditorProps) => {
  const formData = useMemo(() => {
    return convertToInputFieldFormData(initialData)
  }, [initialData])

  const handleSubmit = useCallback(
    (value: FormData, moreInfo?: MoreInfo) => {
      const inputFieldData = convertFormDataToINputField(value)
      onSubmit(inputFieldData, moreInfo)
    },
    [onSubmit],
  )

  return (
    <InputFieldForm
      initialData={formData}
      supportFile
      onCancel={onClose}
      onSubmit={handleSubmit}
      isEditMode={!!initialData}
    />
  )
}

export default InputFieldEditorPanel
