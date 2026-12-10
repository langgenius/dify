import type { ComponentProps } from 'react'
import type { FileUpload } from '@/app/components/base/features/types'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { TransferMethod } from '@/types/app'
import FileFromLinkOrLocal from '../file-from-link-or-local'

type FileUploaderInChatInputProps = {
  fileConfig: FileUpload
  readonly?: boolean
}

type AttachmentTriggerProps = ComponentProps<'button'> & {
  readonly?: boolean
}

const AttachmentTrigger = ({ readonly, ...props }: AttachmentTriggerProps) => {
  const { t } = useTranslation(['common'])

  return (
    <button
      {...props}
      type="button"
      aria-label={t(($) => $['fileUploader.uploadFromComputer'], { ns: 'common' })}
      className={cn(
        'inline-flex size-8 shrink-0 items-center justify-center rounded-lg p-1.5 text-text-tertiary',
        'hover:bg-state-base-hover hover:text-text-secondary',
        'focus-visible:-outline-offset-2',
        'data-popup-open:bg-state-base-hover',
        'disabled:cursor-not-allowed disabled:text-text-disabled disabled:hover:bg-transparent disabled:hover:text-text-disabled',
      )}
      disabled={readonly}
    >
      <span className="i-ri-attachment-line size-5" aria-hidden="true" />
    </button>
  )
}

const FileUploaderInChatInput = ({ fileConfig, readonly }: FileUploaderInChatInputProps) => {
  return (
    <span className="inline-flex size-8 shrink-0 items-center justify-center">
      {readonly ? (
        <AttachmentTrigger readonly={readonly} />
      ) : (
        <FileFromLinkOrLocal
          trigger={<AttachmentTrigger readonly={readonly} />}
          fileConfig={fileConfig}
          showFromLocal={fileConfig?.allowed_file_upload_methods?.includes(
            TransferMethod.local_file,
          )}
          showFromLink={fileConfig?.allowed_file_upload_methods?.includes(
            TransferMethod.remote_url,
          )}
        />
      )}
    </span>
  )
}

export default memo(FileUploaderInChatInput)
