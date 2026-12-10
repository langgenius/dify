import type { FileEntity } from '@/app/components/base/file-uploader/types'
import { Input } from '@langgenius/dify-ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
} from '@langgenius/dify-ui/select'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useCallback, useId } from 'react'
import { useTranslation } from 'react-i18next'
import FileUploaderInAttachmentWrapper from '@/app/components/base/file-uploader/file-uploader-in-attachment'
import { InputVarType } from '@/app/components/workflow/types'

const toAppInputFile = (file: FileEntity): FileEntity => {
  if (file.progress !== 100 || !file.uploadedId) return file
  const persistedFile = { ...file }
  delete persistedFile.originalFile
  return persistedFile
}

type AppInputs = Record<string, any>

type AppInputFieldProps = {
  form: any
  labelId: string
  inputs: AppInputs
  onFormChange: (variable: string, value: any) => void
}
const AppInputField = ({ form, labelId, inputs, onFormChange }: AppInputFieldProps) => {
  const { label, variable, options } = form
  if (form.type === InputVarType.textInput) {
    return (
      <Input
        aria-labelledby={labelId}
        value={inputs[variable] || ''}
        onValueChange={(value) => onFormChange(variable, value)}
        placeholder={label}
      />
    )
  }
  if (form.type === InputVarType.number) {
    return (
      <Input
        aria-labelledby={labelId}
        type="number"
        value={inputs[variable] || ''}
        onValueChange={(value) => onFormChange(variable, value)}
        placeholder={label}
      />
    )
  }
  if (form.type === InputVarType.paragraph) {
    return (
      <Textarea
        aria-labelledby={labelId}
        value={inputs[variable] || ''}
        onValueChange={(value) => onFormChange(variable, value)}
        placeholder={label}
      />
    )
  }
  if (form.type === InputVarType.select) {
    const selectOptions: Array<{ value: string; name: string }> = options.map((option: string) => ({
      value: option,
      name: option,
    }))
    const selectedOption =
      selectOptions.find((option) => option.value === (inputs[variable] || '')) ?? null

    return (
      <Select
        value={selectedOption?.value ?? null}
        onValueChange={(value) => value && onFormChange(variable, value)}
      >
        <SelectTrigger aria-labelledby={labelId} className="w-full">
          {selectedOption?.name ?? label}
        </SelectTrigger>
        <SelectContent>
          {selectOptions.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              <SelectItemText>{option.name}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    )
  }
  if (form.type === InputVarType.singleFile) {
    return (
      <FileUploaderInAttachmentWrapper
        value={inputs[variable] ? [inputs[variable]] : []}
        onChange={(files) =>
          onFormChange(variable, files[0] ? toAppInputFile(files[0]) : undefined)
        }
        fileConfig={{
          allowed_file_types: form.allowed_file_types,
          allowed_file_extensions: form.allowed_file_extensions,
          allowed_file_upload_methods: form.allowed_file_upload_methods,
          number_limits: 1,
          fileUploadConfig: form.fileUploadConfig,
        }}
      />
    )
  }
  if (form.type === InputVarType.multiFiles) {
    return (
      <FileUploaderInAttachmentWrapper
        value={inputs[variable]}
        onChange={(files) => onFormChange(variable, files.map(toAppInputFile))}
        fileConfig={{
          allowed_file_types: form.allowed_file_types,
          allowed_file_extensions: form.allowed_file_extensions,
          allowed_file_upload_methods: form.allowed_file_upload_methods,
          number_limits: form.max_length,
          fileUploadConfig: form.fileUploadConfig,
        }}
      />
    )
  }
  return null
}

type Props = {
  inputsForms: any[]
  inputs: AppInputs
  inputsRef: any
  onFormChange: (value: AppInputs) => void
}
const AppInputsForm = ({ inputsForms, inputs, inputsRef, onFormChange }: Props) => {
  const { t } = useTranslation(['workflow'])
  const baseId = useId()

  const handleFormChange = useCallback(
    (variable: string, value: any) => {
      const nextInputs = { ...inputsRef.current }
      if (value === undefined) delete nextInputs[variable]
      else nextInputs[variable] = value
      onFormChange(nextInputs)
    },
    [onFormChange, inputsRef],
  )

  if (!inputsForms.length) return null

  return (
    <div className="flex flex-col gap-4 px-4 py-2">
      {inputsForms.map((form) => {
        const labelId = `${baseId}-${form.variable}-label`

        return (
          <div key={form.variable}>
            <div className="mb-1 flex h-6 items-center gap-1 system-sm-semibold text-text-secondary">
              <div id={labelId} className="truncate">
                {form.label}
              </div>
              {!form.required && (
                <span className="system-xs-regular text-text-tertiary">
                  {t(($) => $['panel.optional'], { ns: 'workflow' })}
                </span>
              )}
            </div>
            <AppInputField
              form={form}
              labelId={labelId}
              inputs={inputs}
              onFormChange={handleFormChange}
            />
          </div>
        )
      })}
    </div>
  )
}

export default AppInputsForm
