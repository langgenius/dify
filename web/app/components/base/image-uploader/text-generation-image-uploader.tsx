import type { ImageFile, VisionSettings } from '@/types/app'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Fragment, useEffect, useEffectEvent, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TransferMethod } from '@/types/app'
import { useImageFiles } from './hooks'
import ImageLinkInput from './image-link-input'
import ImageList from './image-list'
import Uploader from './uploader'

type PasteImageLinkButtonProps = {
  onUpload: (imageFile: ImageFile) => void
  disabled?: boolean
}
const PasteImageLinkButton = ({ onUpload, disabled }: PasteImageLinkButtonProps) => {
  const { t } = useTranslation(['common'])
  const [open, setOpen] = useState(false)

  const handleUpload = (imageFile: ImageFile) => {
    setOpen(false)
    onUpload(imageFile)
  }

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (disabled) {
          details.cancel()
          return
        }
        setOpen(nextOpen)
      }}
    >
      <PopoverTrigger
        disabled={disabled}
        render={
          <button
            type="button"
            className="relative flex h-8 items-center justify-center rounded-lg bg-components-button-tertiary-bg px-3 text-xs text-text-tertiary hover:bg-components-button-tertiary-bg-hover disabled:cursor-not-allowed"
          >
            <span aria-hidden className="me-2 i-custom-vender-line-general-link-03 size-4" />
            {t(($) => $['imageUploader.pasteImageLink'], { ns: 'common' })}
          </button>
        }
      />
      <PopoverContent
        side="top"
        align="start"
        sideOffset={0}
        className="border-none bg-transparent shadow-none"
      >
        <div className="w-[320px] rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg p-2 shadow-lg">
          <ImageLinkInput onUpload={handleUpload} />
        </div>
      </PopoverContent>
    </Popover>
  )
}

type TextGenerationImageUploaderProps = {
  settings: VisionSettings
  onFilesChange: (files: ImageFile[]) => void
  disabled?: boolean
}
const TextGenerationImageUploader = ({
  settings,
  onFilesChange,
  disabled,
}: TextGenerationImageUploaderProps) => {
  const { t } = useTranslation(['common'])

  const { files, onUpload, onRemove, onImageLinkLoadError, onImageLinkLoadSuccess, onReUpload } =
    useImageFiles()

  const handleFilesChange = useEffectEvent((nextFiles: ImageFile[]) => {
    onFilesChange(nextFiles)
  })

  useEffect(() => {
    handleFilesChange(files)
  }, [files])

  const localUpload = (
    <Uploader
      onUpload={onUpload}
      disabled={files.length >= settings.number_limits || disabled}
      limit={+settings.image_file_size_limit!}
    >
      {(hovering) => (
        <span
          className={`flex h-8 cursor-pointer items-center justify-center rounded-lg bg-components-button-tertiary-bg px-3 text-xs text-text-tertiary ${hovering && 'hover:bg-components-button-tertiary-bg-hover'} `}
        >
          <span aria-hidden className="me-2 i-custom-vender-line-images-image-plus size-4" />
          {t(($) => $['imageUploader.uploadFromComputer'], { ns: 'common' })}
        </span>
      )}
    </Uploader>
  )

  const urlUpload = (
    <PasteImageLinkButton
      onUpload={onUpload}
      disabled={files.length >= settings.number_limits || disabled}
    />
  )

  return (
    <div>
      <div className="mb-1">
        <ImageList
          list={files}
          onRemove={onRemove}
          onReUpload={onReUpload}
          onImageLinkLoadError={onImageLinkLoadError}
          onImageLinkLoadSuccess={onImageLinkLoadSuccess}
        />
      </div>
      <div
        className={`grid gap-1 ${settings.transfer_methods.length === 2 ? 'grid-cols-2' : 'grid-cols-1'}`}
        data-testid="upload-actions"
      >
        {settings.transfer_methods.map((method) => {
          if (method === TransferMethod.local_file)
            return <Fragment key={TransferMethod.local_file}>{localUpload}</Fragment>

          if (method === TransferMethod.remote_url)
            return <Fragment key={TransferMethod.remote_url}>{urlUpload}</Fragment>

          return null
        })}
      </div>
    </div>
  )
}

export default TextGenerationImageUploader
