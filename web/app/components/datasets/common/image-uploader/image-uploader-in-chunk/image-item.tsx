import type { FileEntity } from '../types'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { ProgressCircle } from '@langgenius/dify-ui/progress'
import { memo, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import FileImageRender from '@/app/components/base/file-uploader/file-image-render'
import { fileIsUploaded } from '../utils'

type ImageItemProps = {
  file: FileEntity
  showDeleteAction?: boolean
  onRemove?: (fileId: string) => void
  onReUpload?: (fileId: string) => void
  onPreview?: (fileId: string) => void
}
const ImageItem = ({ file, showDeleteAction, onRemove, onReUpload, onPreview }: ImageItemProps) => {
  const { t } = useTranslation(['common', 'custom'])
  const { id, name, progress, base64Url, sourceUrl } = file
  const viewLabel = name
    ? `${t(($) => $['operation.view'], { ns: 'common' })} ${name}`
    : t(($) => $['operation.view'], { ns: 'common' })

  const handlePreview = useCallback(
    (e: React.MouseEvent<HTMLButtonElement>) => {
      e.stopPropagation()
      e.preventDefault()
      onPreview?.(id)
    },
    [onPreview, id],
  )

  const handleRemove = useCallback(
    (e: React.MouseEvent<HTMLButtonElement>) => {
      e.stopPropagation()
      e.preventDefault()
      onRemove?.(id)
    },
    [onRemove, id],
  )

  const handleReUpload = useCallback(
    (e: React.MouseEvent<HTMLButtonElement>) => {
      e.stopPropagation()
      e.preventDefault()
      onReUpload?.(id)
    },
    [onReUpload, id],
  )

  return (
    <div className="group/file-image relative">
      <button
        type="button"
        aria-label={viewLabel}
        className="block border-0 bg-transparent p-0 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={handlePreview}
      >
        <FileImageRender className="h-17 w-17 shadow-md" imageUrl={base64Url || sourceUrl || ''} />
      </button>
      {showDeleteAction && (
        <IconButton
          aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
          variant="secondary"
          size="sm"
          className="pointer-events-none absolute -inset-e-1.5 -top-1.5 z-11 rounded-full opacity-0 group-focus-within/file-image:pointer-events-auto group-focus-within/file-image:opacity-100 group-hover/file-image:pointer-events-auto group-hover/file-image:opacity-100"
          onClick={handleRemove}
        >
          <span
            aria-hidden
            className="i-ri-close-line size-4 text-components-button-secondary-text"
          />
        </IconButton>
      )}
      {progress >= 0 && !fileIsUploaded(file) && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center border-2 border-effects-image-frame bg-background-overlay-alt">
          <ProgressCircle
            value={progress}
            color="white"
            aria-label={t(($) => $.uploading, { ns: 'custom' })}
          />
        </div>
      )}
      {progress === -1 && (
        <button
          type="button"
          aria-label={t(($) => $['operation.retry'], { ns: 'common' })}
          className="absolute inset-0 z-10 flex items-center justify-center border-2 border-state-destructive-border bg-background-overlay-destructive outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={handleReUpload}
        >
          <span
            aria-hidden
            className="i-custom-vender-other-replay-line size-5 text-text-primary-on-surface"
          />
        </button>
      )}
    </div>
  )
}

export default memo(ImageItem)
