import type { ComponentProps, Ref } from 'react'
import type { FileEntity } from '../types'
import type { FileUpload } from '@/app/components/base/features/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useImperativeHandle } from 'react'
import { useTranslation } from 'react-i18next'
import { TransferMethod } from '@/types/app'
import FileFromLinkOrLocal from '../file-from-link-or-local'
import FileInput from '../file-input'
import { useFile } from '../hooks'
import { FileContextProvider } from '../provider'
import { useStore } from '../store'
import FileItem from './file-item'

type Option = {
  value: string
  label: string
  icon: React.JSX.Element
}
type UploadTriggerProps = ComponentProps<'button'> & {
  option: Option
  fileConfig: FileUpload
  disabled: boolean
}
const UploadTrigger = ({ option, fileConfig, disabled, ...props }: UploadTriggerProps) => {
  return (
    <Button
      {...props}
      variant="tertiary"
      className={cn(
        'relative w-full min-w-0',
        'data-popup-open:bg-components-button-tertiary-bg-hover',
      )}
      disabled={disabled}
    >
      <span className="shrink-0">{option.icon}</span>
      <span className="min-w-0 truncate">{option.label}</span>
      {option.value === TransferMethod.local_file && <FileInput fileConfig={fileConfig} />}
    </Button>
  )
}
type UploadOptionProps = {
  option: Option
  fileConfig: FileUpload
  disabled: boolean
}
const UploadOption = ({ option, fileConfig, disabled }: UploadOptionProps) => {
  if (
    option.value === TransferMethod.local_file &&
    fileConfig?.allowed_file_upload_methods?.includes(TransferMethod.local_file)
  ) {
    return (
      <div key={option.value} className="min-w-0 flex-1">
        <UploadTrigger option={option} fileConfig={fileConfig} disabled={disabled} />
      </div>
    )
  }

  if (
    option.value === TransferMethod.remote_url &&
    fileConfig?.allowed_file_upload_methods?.includes(TransferMethod.remote_url)
  ) {
    return (
      <div key={option.value} className="min-w-0 flex-1">
        <FileFromLinkOrLocal
          showFromLocal={false}
          trigger={<UploadTrigger option={option} fileConfig={fileConfig} disabled={disabled} />}
          fileConfig={fileConfig}
        />
      </div>
    )
  }

  return null
}
export type FileUploaderInAttachmentRef = {
  clear: () => void
}
type FileUploaderInAttachmentProps = {
  ref?: Ref<FileUploaderInAttachmentRef>
  isDisabled?: boolean
  fileConfig: FileUpload
}
const FileUploaderInAttachment = ({
  ref,
  isDisabled,
  fileConfig,
}: FileUploaderInAttachmentProps) => {
  const { t } = useTranslation(['common'])
  const files = useStore((s) => s.files)
  const { handleRemoveFile, handleReUploadFile, handleClearFiles } = useFile(fileConfig)
  useImperativeHandle(ref, () => ({ clear: handleClearFiles }), [handleClearFiles])
  const options = [
    {
      value: TransferMethod.local_file,
      label: t(($) => $['fileUploader.uploadFromComputer'], { ns: 'common' }),
      icon: <span aria-hidden="true" className="i-ri-upload-cloud-2-line size-4" />,
    },
    {
      value: TransferMethod.remote_url,
      label: t(($) => $['fileUploader.pasteFileLink'], { ns: 'common' }),
      icon: <span aria-hidden="true" className="i-ri-link size-4" />,
    },
  ]
  const isUploadDisabled = !!(fileConfig.number_limits && files.length >= fileConfig.number_limits)

  return (
    <div>
      {!isDisabled && (
        <div className="flex items-center gap-1">
          {options.map((option) => (
            <UploadOption
              key={option.value}
              option={option}
              fileConfig={fileConfig}
              disabled={isUploadDisabled}
            />
          ))}
        </div>
      )}
      <div className="mt-1 space-y-1">
        {files.map((file) => (
          <FileItem
            key={file.id}
            file={file}
            showDeleteAction={!isDisabled}
            showDownloadAction={false}
            onRemove={() => handleRemoveFile(file.id)}
            onReUpload={() => handleReUploadFile(file.id)}
            canPreview={fileConfig.preview_config?.file_type_list?.includes(file.type)}
            previewMode={fileConfig.preview_config?.mode}
          />
        ))}
      </div>
    </div>
  )
}

export type FileUploaderInAttachmentWrapperProps = {
  ref?: Ref<FileUploaderInAttachmentRef>
  value?: FileEntity[]
  onChange: (files: FileEntity[]) => void
  fileConfig: FileUpload
  isDisabled?: boolean
}
const FileUploaderInAttachmentWrapper = ({
  ref,
  value,
  onChange,
  fileConfig,
  isDisabled,
}: FileUploaderInAttachmentWrapperProps) => {
  return (
    <FileContextProvider value={value} onChange={onChange}>
      <FileUploaderInAttachment ref={ref} isDisabled={isDisabled} fileConfig={fileConfig} />
    </FileContextProvider>
  )
}

export default FileUploaderInAttachmentWrapper
