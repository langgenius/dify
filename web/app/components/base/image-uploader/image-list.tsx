import type { ImageFile } from '@/types/app'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TransferMethod } from '@/types/app'
import ImagePreview from './image-preview'

type ImageListProps = {
  list: ImageFile[]
  readonly?: boolean
  onRemove?: (imageFileId: string) => void
  onReUpload?: (imageFileId: string) => void
  onImageLinkLoadSuccess?: (imageFileId: string) => void
  onImageLinkLoadError?: (imageFileId: string) => void
}

type ImageThumbnailProps = {
  readonly item: ImageFile
  readonly onImageLinkLoadSuccess?: (imageFileId: string) => void
  readonly onImageLinkLoadError?: (imageFileId: string) => void
}

const ImageThumbnail = ({
  item,
  onImageLinkLoadSuccess,
  onImageLinkLoadError,
}: ImageThumbnailProps) => {
  const handleImageLinkLoadSuccess = () => {
    if (item.type === TransferMethod.remote_url && onImageLinkLoadSuccess && item.progress !== -1) {
      onImageLinkLoadSuccess(item._id)
    }
  }
  const handleImageLinkLoadError = () => {
    if (item.type === TransferMethod.remote_url && onImageLinkLoadError)
      onImageLinkLoadError(item._id)
  }

  return (
    <img
      className="block h-16 w-16 rounded-lg border-[0.5px] border-black/5 object-cover"
      alt={item.progress === 100 ? '' : (item.file?.name ?? '')}
      onLoad={handleImageLinkLoadSuccess}
      onError={handleImageLinkLoadError}
      src={item.type === TransferMethod.remote_url ? item.url : item.base64Url}
    />
  )
}

const ImageList = ({
  list,
  readonly,
  onRemove,
  onReUpload,
  onImageLinkLoadSuccess,
  onImageLinkLoadError,
}: ImageListProps) => {
  const { t } = useTranslation(['common'])
  const [imagePreviewUrl, setImagePreviewUrl] = useState('')

  return (
    <>
      <ul
        className="flex flex-wrap"
        // Safari list semantics: Dify's preflight removes list markers.
        role="list"
        aria-label={t(($) => $['imageUploader.imageList'], { ns: 'common' })}
      >
        {list.map((item, index) => (
          <li
            key={item._id}
            className="group relative me-1 rounded-lg border-[0.5px] border-black/5"
          >
            {item.type === TransferMethod.local_file && item.progress !== 100 && (
              <>
                <div
                  className="absolute inset-0 z-1 flex items-center justify-center bg-black/30"
                  style={{ left: item.progress > -1 ? `${item.progress}%` : 0 }}
                >
                  {item.progress === -1 && (
                    <button
                      type="button"
                      aria-label={t(($) => $['operation.retry'], { ns: 'common' })}
                      className="size-5 border-none bg-transparent p-0 text-white focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-white focus-visible:outline-solid"
                      onClick={() => onReUpload?.(item._id)}
                    >
                      <span
                        className="i-custom-vender-line-arrows-refresh-ccw-01 size-5"
                        aria-hidden="true"
                      />
                    </button>
                  )}
                </div>
                {item.progress > -1 && (
                  <span className="absolute inset-s-[50%] top-[50%] z-1 translate-x-[-50%] translate-y-[-50%] text-sm text-white mix-blend-lighten">
                    {item.progress}%
                  </span>
                )}
              </>
            )}
            {item.type === TransferMethod.remote_url && item.progress !== 100 && (
              <div
                className={`absolute inset-0 z-1 flex items-center justify-center rounded-lg border ${
                  item.progress === -1
                    ? 'border-[#DC6803] bg-[#FEF0C7]'
                    : 'border-transparent bg-black/16'
                } `}
                data-testid="image-error-container"
              >
                {item.progress > -1 && (
                  <span
                    className="i-ri-loader-2-line size-5 animate-spin text-white"
                    data-testid="image-loader"
                  />
                )}
                {item.progress === -1 && (
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <span
                          aria-hidden
                          className="i-custom-vender-solid-alertsAndFeedback-alert-triangle h-4 w-4 text-[#DC6803]"
                        />
                      }
                    />
                    <TooltipContent>
                      {t(($) => $['imageUploader.pasteImageLinkInvalid'], { ns: 'common' })}
                    </TooltipContent>
                  </Tooltip>
                )}
              </div>
            )}
            {item.progress === 100 ? (
              <button
                type="button"
                aria-label={t(($) => $['imageGallery.previewImage'], {
                  ns: 'common',
                  index: index + 1,
                  total: list.length,
                })}
                className="block appearance-none rounded-lg border-0 bg-transparent p-0 leading-none"
                onClick={() =>
                  setImagePreviewUrl(
                    (item.type === TransferMethod.remote_url ? item.url : item.base64Url) as string,
                  )
                }
              >
                <ImageThumbnail
                  item={item}
                  onImageLinkLoadSuccess={onImageLinkLoadSuccess}
                  onImageLinkLoadError={onImageLinkLoadError}
                />
              </button>
            ) : (
              <ImageThumbnail
                item={item}
                onImageLinkLoadSuccess={onImageLinkLoadSuccess}
                onImageLinkLoadError={onImageLinkLoadError}
              />
            )}
            {!readonly && (
              <button
                type="button"
                className={cn(
                  'absolute -inset-e-2.25 -top-2.25 z-10 h-4.5 w-4.5 items-center justify-center border-none bg-transparent p-0',
                  'rounded-2xl shadow-lg hover:bg-state-base-hover',
                  item.progress === -1 ? 'flex' : 'hidden group-hover:flex',
                )}
                onClick={() => onRemove?.(item._id)}
                aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
              >
                <span className="i-ri-close-line size-3 text-text-tertiary" aria-hidden="true" />
              </button>
            )}
          </li>
        ))}
      </ul>
      <ImagePreview
        open={Boolean(imagePreviewUrl)}
        url={imagePreviewUrl}
        onCancel={() => setImagePreviewUrl('')}
        title=""
      />
    </>
  )
}

export default ImageList
