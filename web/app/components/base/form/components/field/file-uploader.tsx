import type { LabelProps } from '../label'
import type { FileUploaderInAttachmentWrapperProps } from '@/app/components/base/file-uploader/file-uploader-in-attachment'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import { cn } from '@langgenius/dify-ui/cn'
import FileUploaderInAttachmentWrapper from '@/app/components/base/file-uploader/file-uploader-in-attachment'
import { useFieldContext } from '../../form-context'
import Label from '../label'

type FileUploaderFieldProps = {
  label: string
  labelOptions?: Omit<LabelProps, 'htmlFor' | 'label'>
  className?: string
} & Omit<FileUploaderInAttachmentWrapperProps, 'value' | 'onChange'>

const FileUploaderField = ({
  label,
  labelOptions,
  className,
  ...inputProps
}: FileUploaderFieldProps) => {
  const field = useFieldContext<FileEntity[]>()

  return (
    <div className={cn('flex flex-col gap-y-0.5', className)}>
      <Label htmlFor={field.name} label={label} {...(labelOptions ?? {})} />
      <FileUploaderInAttachmentWrapper
        value={field.state.value}
        onChange={(value) => field.handleChange(value)}
        {...inputProps}
      />
    </div>
  )
}

export default FileUploaderField
