import type { FileEntity } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { ProgressCircle } from '@langgenius/dify-ui/progress'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PreviewMode } from '@/app/components/base/features/types'
import ImagePreview from '@/app/components/base/image-uploader/image-preview'
import { SupportUploadFileTypes } from '@/app/components/workflow/types'
import { downloadUrl } from '@/utils/download'
import { formatFileSize } from '@/utils/format'
import FileImageRender from '../file-image-render'
import { FilePreviewContent } from '../file-preview-content'
import FileTypeIcon from '../file-type-icon'
import {
  fileIsUploaded,
  getFileAppearanceType,
  getFileExtension,
  getFilePreviewKind,
} from '../utils'

type FileInAttachmentItemProps = {
  file: FileEntity
  showDeleteAction?: boolean
  showDownloadAction?: boolean
  onRemove?: (fileId: string) => void
  onReUpload?: (fileId: string) => void
  canPreview?: boolean
  previewMode?: PreviewMode
}
const FileInAttachmentItem = ({
  file,
  showDeleteAction,
  showDownloadAction = true,
  onRemove,
  onReUpload,
  canPreview,
  previewMode = PreviewMode.CurrentPage,
}: FileInAttachmentItemProps) => {
  const { t } = useTranslation(['common', 'custom'])
  const { id, name, type, progress, supportFileType, base64Url, url, isRemote } = file
  const ext = getFileExtension(name, type, isRemote)
  const isImageFile = supportFileType === SupportUploadFileTypes.image
  const fileUrl = url || base64Url
  const [imagePreviewUrl, setImagePreviewUrl] = useState('')
  const previewKind = canPreview && !isImageFile ? getFilePreviewKind(file) : undefined
  const canOpenNewPage = Boolean(canPreview && previewMode === PreviewMode.NewPage && fileUrl)
  const fileInfoContent = (
    <>
      <span className="flex size-12 shrink-0 items-center justify-center">
        {isImageFile && <FileImageRender className="size-8" imageUrl={base64Url || url || ''} />}
        {!isImageFile && <FileTypeIcon type={getFileAppearanceType(name, type)} size="xl" />}
      </span>
      <span className="me-1 w-0 grow">
        <span
          className="mb-0.5 flex items-center truncate system-xs-medium text-text-secondary"
          title={file.name}
        >
          <span className="truncate">{name}</span>
        </span>
        <span className="flex items-center system-2xs-medium-uppercase text-text-tertiary">
          {ext && <span>{ext.toLowerCase()}</span>}
          {ext && <span className="mx-1 system-2xs-medium">•</span>}
          {!!file.size && <span>{formatFileSize(file.size)}</span>}
        </span>
      </span>
    </>
  )
  return (
    <>
      <div
        className={cn(
          'flex h-12 items-center rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg pe-3 shadow-xs',
          progress === -1 && 'border-state-destructive-border bg-state-destructive-hover',
        )}
      >
        {canOpenNewPage ? (
          <button
            type="button"
            className="flex min-w-0 grow items-center rounded-s-lg border-0 bg-transparent p-0 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => window.open(fileUrl, '_blank')}
          >
            {fileInfoContent}
          </button>
        ) : (
          <div className="flex min-w-0 grow items-center">{fileInfoContent}</div>
        )}
        <div className="flex shrink-0 items-center">
          {progress >= 0 && !fileIsUploaded(file) && (
            <ProgressCircle
              className="me-2.5"
              value={progress}
              aria-label={t(($) => $.uploading, { ns: 'custom' })}
            />
          )}
          {progress === -1 && (
            <IconButton
              aria-label={`${t(($) => $['operation.retry'], { ns: 'common' })} ${name}`}
              className="me-1"
              onClick={(e) => {
                e.stopPropagation()
                onReUpload?.(id)
              }}
            >
              <span
                aria-hidden="true"
                className="i-custom-vender-other-replay-line size-4 text-text-tertiary"
              />
            </IconButton>
          )}
          {showDeleteAction && (
            <IconButton
              aria-label={`${t(($) => $['operation.remove'], { ns: 'common' })} ${name}`}
              onClick={(e) => {
                e.stopPropagation()
                onRemove?.(id)
              }}
            >
              <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
            </IconButton>
          )}
          {canPreview && isImageFile && (
            <IconButton
              aria-label={`${t(($) => $['operation.view'], { ns: 'common' })} ${name}`}
              className="me-1"
              disabled={!fileUrl}
              onClick={(e) => {
                e.stopPropagation()
                setImagePreviewUrl(fileUrl || '')
              }}
            >
              <span aria-hidden="true" className="i-ri-eye-line size-4" />
            </IconButton>
          )}
          {previewKind && (
            <Dialog disablePointerDismissal>
              <DialogTrigger
                render={
                  <IconButton
                    aria-label={`${t(($) => $['operation.view'], { ns: 'common' })} ${name}`}
                    className="me-1"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <span aria-hidden="true" className="i-ri-eye-line size-4" />
                  </IconButton>
                }
              />
              <FilePreviewContent file={file} kind={previewKind} />
            </Dialog>
          )}
          {showDownloadAction && (
            <IconButton
              aria-label={`${t(($) => $['operation.download'], { ns: 'common' })} ${name}`}
              disabled={!fileUrl}
              onClick={(e) => {
                e.stopPropagation()
                if (fileUrl) downloadUrl({ url: fileUrl, fileName: name, target: '_blank' })
              }}
            >
              <span aria-hidden="true" className="i-ri-download-line size-4" />
            </IconButton>
          )}
        </div>
      </div>
      <ImagePreview
        open={Boolean(imagePreviewUrl && canPreview)}
        title={name}
        url={imagePreviewUrl}
        onCancel={() => setImagePreviewUrl('')}
      />
    </>
  )
}

export default memo(FileInAttachmentItem)
