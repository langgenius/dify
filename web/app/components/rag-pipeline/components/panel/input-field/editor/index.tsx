import type { FormData } from './form/types'
import type { MoreInfo } from '@/app/components/workflow/types'
import type { InputVar } from '@/models/pipeline'
import InputFieldForm from './form'
import { convertFormDataToINputField, convertToInputFieldFormData } from './utils'

export type InputFieldEditorProps = {
  onClose: () => void
  onSubmit: (data: InputVar, moreInfo?: MoreInfo) => void
  initialData?: InputVar
}

const InputFieldEditorPanel = ({ onClose, onSubmit, initialData }: InputFieldEditorProps) => {
  const formData = convertToInputFieldFormData(initialData)

  const handleSubmit = (value: FormData, moreInfo?: MoreInfo) => {
    const inputFieldData = convertFormDataToINputField(value)
    onSubmit(inputFieldData, moreInfo)
  }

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
