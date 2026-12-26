import type { Ref } from 'react'
import type { Area, CropperProps } from 'react-easy-crop'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
} from '@langgenius/dify-ui/slider'
import { useEffect, useId, useRef, useState } from 'react'
import Cropper from 'react-easy-crop'
import { useTranslation } from 'react-i18next'
import { ALLOW_FILE_EXTENSIONS } from '@/types/app'
import { checkIsAnimatedImage } from './image-crop'

export type ImageIconInputValue =
  | { type: 'file'; file: File }
  | { type: 'crop'; url: string; area: Area; fileName: string }

export type ImageIconInputProps = {
  previewUrl?: string
  initialFocusRef?: Ref<HTMLButtonElement>
  disabled?: boolean
  className?: string
  cropShape?: CropperProps['cropShape']
  onChange?: (value: ImageIconInputValue | null) => void
}

export function ImageIconInput({
  className,
  cropShape,
  onChange,
  initialFocusRef,
  previewUrl,
  disabled = false,
}: ImageIconInputProps) {
  const { t } = useTranslation(['common', 'app', 'datasetCreation'])
  const [inputImage, setInputImage] = useState<{ file: File; url: string; animated: boolean }>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [crop, setCrop] = useState({ x: 0, y: 0 })
  const [zoom, setZoom] = useState(1)
  const selectionRef = useRef(0)
  // The cropper also reports a crop when it is only resized. Report the ones an edit causes:
  // `once` covers loading and zooming, `interaction` lasts from its start to its end.
  const cropEditRef = useRef<'none' | 'once' | 'interaction'>('none')
  const hintId = useId()
  const errorId = useId()
  const emptyDescribedBy = error ? `${hintId} ${errorId}` : hintId
  const changeDescribedBy = error ? errorId : undefined
  useEffect(
    () => () => {
      selectionRef.current += 1
    },
    [],
  )
  useEffect(
    () => () => {
      if (inputImage) URL.revokeObjectURL(inputImage.url)
    },
    [inputImage],
  )

  const selectFile = async (file: File) => {
    if (!ALLOW_FILE_EXTENSIONS.includes(file.type.split('/')[1]!) || file.size > 3 * 1024 * 1024) {
      setError(
        file.size > 3 * 1024 * 1024
          ? t(($) => $['imageUploader.uploadFromComputerLimit'], { ns: 'common', size: 3 })
          : t(($) => $['imageInput.supportedFormats'], { ns: 'common' }),
      )
      return
    }
    const selection = ++selectionRef.current
    setPending(true)
    setError('')
    setInputImage(undefined)
    onChange?.(null)
    try {
      const animated = await checkIsAnimatedImage(file)
      if (selection !== selectionRef.current) return
      setCrop({ x: 0, y: 0 })
      setZoom(1)
      cropEditRef.current = 'once'
      setInputImage({ file, url: URL.createObjectURL(file), animated })
      if (animated) onChange?.({ type: 'file', file })
    } catch {
      if (selection === selectionRef.current)
        setError(t(($) => $['imageUploader.uploadFromComputerReadError'], { ns: 'common' }))
    } finally {
      if (selection === selectionRef.current) setPending(false)
    }
  }
  const handleZoomChange = (value: number) => {
    if (cropEditRef.current === 'none') cropEditRef.current = 'once'
    setZoom(value)
  }
  const showPreview = !inputImage && !!previewUrl
  const handleImageError = () => {
    setInputImage(undefined)
    onChange?.(null)
    setError(t(($) => $['imageUploader.uploadFromComputerReadError'], { ns: 'common' }))
  }

  return (
    <FileDrop
      accept={ALLOW_FILE_EXTENSIONS.flatMap((ext) => [`.${ext}`, `image/${ext}`]).join(',')}
      disabled={disabled}
      onFileSelect={(file) => void selectFile(file)}
      onFilesReject={(rejections) => {
        setError(
          rejections.some(({ reason }) => reason === 'count')
            ? t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' })
            : t(($) => $['imageInput.supportedFormats'], { ns: 'common' }),
        )
      }}
      className={cn('group/image-drop flex w-full flex-col p-3', className)}
      data-testid="image-drop"
    >
      <div
        className={cn(
          'relative flex flex-1 flex-col items-center justify-center overflow-hidden text-center',
          showPreview
            ? 'min-h-46 gap-3'
            : 'min-h-60 gap-2 rounded-[10px] border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-4 py-3 text-text-secondary',
          'group-data-dragging/image-drop:border-components-dropzone-border-accent group-data-dragging/image-drop:bg-components-dropzone-bg-accent',
        )}
      >
        {showPreview ? (
          <>
            <img
              src={previewUrl}
              alt={t(($) => $['iconPicker.image'], { ns: 'app' })}
              className="size-16 rounded-2xl object-contain"
            />
            <FileDropTrigger
              ref={initialFocusRef}
              aria-describedby={changeDescribedBy}
              render={<Button />}
            >
              {t(($) => $['operation.change'], { ns: 'common' })}
            </FileDropTrigger>
          </>
        ) : inputImage ? (
          inputImage.animated ? (
            <img
              src={inputImage.url}
              alt={t(($) => $['iconPicker.image'], { ns: 'app' })}
              className="absolute inset-0 size-full object-contain"
              data-testid="animated-image"
              onError={handleImageError}
            />
          ) : (
            <div inert={disabled}>
              <Cropper
                image={inputImage.url}
                crop={crop}
                zoom={zoom}
                aspect={1}
                cropShape={cropShape}
                onCropChange={setCrop}
                onZoomChange={handleZoomChange}
                onInteractionStart={() => {
                  cropEditRef.current = 'interaction'
                }}
                onInteractionEnd={() => {
                  cropEditRef.current = 'none'
                }}
                mediaProps={{ onError: handleImageError }}
                cropperProps={{
                  role: 'group',
                  'aria-label': t(($) => $['iconPicker.crop'], { ns: 'app' }),
                }}
                classes={{
                  cropAreaClassName:
                    'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid',
                }}
                onCropComplete={(_, area) => {
                  if (cropEditRef.current === 'none') return
                  if (cropEditRef.current === 'once') cropEditRef.current = 'none'
                  onChange?.({
                    type: 'crop',
                    url: inputImage.url,
                    area,
                    fileName: inputImage.file.name,
                  })
                }}
              />
            </div>
          )
        ) : (
          <>
            <span className="i-ri-image-add-line size-5 text-text-tertiary" aria-hidden="true" />
            <div className="system-sm-medium">
              {t(($) => $['imageInput.dropImageHere'], { ns: 'common' })}{' '}
              <FileDropTrigger
                ref={initialFocusRef}
                aria-describedby={emptyDescribedBy}
                className="rounded-sm text-text-accent hover:not-data-disabled:underline active:not-data-disabled:opacity-80 data-disabled:text-text-disabled"
              >
                {t(($) => $['imageInput.browse'], { ns: 'common' })}
              </FileDropTrigger>
            </div>
            <div id={hintId} className="system-xs-regular text-text-tertiary">
              {t(($) => $['imageInput.supportedFormats'], { ns: 'common' })}
            </div>
          </>
        )}
      </div>
      {pending && <p role="status">{t(($) => $.loading, { ns: 'common' })}</p>}
      {error && (
        <p id={errorId} role="alert" className="mt-2 text-text-destructive">
          {error}
        </p>
      )}
      {inputImage && (
        <div className="mt-3 flex items-center justify-end gap-2">
          {!inputImage.animated && (
            <Slider
              disabled={disabled}
              min={1}
              max={3}
              step={0.1}
              value={zoom}
              onValueChange={handleZoomChange}
              className="min-w-0 flex-1 items-center gap-2"
            >
              <SliderLabel className="shrink-0 system-xs-regular">
                {t(($) => $['iconPicker.zoom'], { ns: 'app' })}
              </SliderLabel>
              <SliderControl>
                <SliderTrack>
                  <SliderIndicator />
                  <SliderThumb />
                </SliderTrack>
              </SliderControl>
            </Slider>
          )}
          <FileDropTrigger aria-describedby={changeDescribedBy} render={<Button />}>
            {t(($) => $['operation.change'], { ns: 'common' })}
          </FileDropTrigger>
        </div>
      )}
    </FileDrop>
  )
}
