import type { HotkeyRegistrationHandle } from '@tanstack/react-hotkeys'
import { Dialog, DialogBackdrop, DialogPopup, DialogPortal } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd } from '@langgenius/dify-ui/kbd'
import { getHotkeyManager, useFormatForDisplay } from '@tanstack/react-hotkeys'
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { formatFileSize } from '@/utils/format'

type CachedImage = {
  blobUrl?: string
  status: 'loading' | 'loaded' | 'error'
  width: number
  height: number
}

const imageCache = new Map<string, CachedImage>()

export type ImageInfo = {
  url: string
  name: string
  size: number
}

type ImagePreviewerProps = {
  open?: boolean
  images: ImageInfo[]
  initialIndex?: number
  onClose: () => void
}

const isSameImageList = (nextImages: ImageInfo[], prevImages: ImageInfo[]) =>
  nextImages.length === prevImages.length &&
  nextImages.every((image, index) => image.url === prevImages[index]?.url)

function ImagePreviewerContent({ images, initialIndex = 0, onClose }: ImagePreviewerProps) {
  const formatForDisplay = useFormatForDisplay()
  const previewRef = useRef<HTMLDivElement>(null)
  const { t } = useTranslation(['common', 'workflow'])
  const [currentIndex, setCurrentIndex] = useState(initialIndex)
  const [cachedImages, setCachedImages] = useState<Record<string, CachedImage>>(() => {
    return images.reduce(
      (acc, image) => {
        acc[image.url] = {
          status: 'loading',
          width: 0,
          height: 0,
        }
        return acc
      },
      {} as Record<string, CachedImage>,
    )
  })
  const isMounted = useRef(false)

  const fetchImage = useCallback(async (image: ImageInfo) => {
    const { url } = image
    // Skip if already cached
    if (imageCache.has(url)) return

    try {
      // oxlint-disable-next-line no-restricted-globals -- Fetch preview image URL bytes into a Blob URL to measure natural image dimensions.
      const res = await fetch(url)
      if (!res.ok) throw new Error(`Failed to load: ${url}`)
      const blob = await res.blob()
      const blobUrl = URL.createObjectURL(blob)

      const img = new Image()
      img.src = blobUrl
      img.onload = () => {
        if (!isMounted.current) return
        imageCache.set(url, {
          blobUrl,
          status: 'loaded',
          width: img.naturalWidth,
          height: img.naturalHeight,
        })
        setCachedImages((prev) => {
          return {
            ...prev,
            [url]: {
              blobUrl,
              status: 'loaded',
              width: img.naturalWidth,
              height: img.naturalHeight,
            },
          }
        })
      }
    } catch {
      if (isMounted.current) {
        setCachedImages((prev) => {
          return {
            ...prev,
            [url]: {
              status: 'error',
              width: 0,
              height: 0,
            },
          }
        })
      }
    }
  }, [])

  useEffect(() => {
    isMounted.current = true

    images.forEach((image) => {
      fetchImage(image)
    })

    return () => {
      isMounted.current = false
      // Cleanup released blob URLs not in current list
      imageCache.forEach(({ blobUrl }, key) => {
        if (blobUrl) URL.revokeObjectURL(blobUrl)
        imageCache.delete(key)
      })
    }
  }, [fetchImage, images])

  const currentImage = useMemo(() => {
    return images[currentIndex]
  }, [images, currentIndex])

  const prevImage = useCallback(() => {
    if (currentIndex === 0) return
    setCurrentIndex((prevIndex) => prevIndex - 1)
  }, [currentIndex])

  const nextImage = useCallback(() => {
    if (currentIndex === images.length - 1) return
    setCurrentIndex((prevIndex) => prevIndex + 1)
  }, [currentIndex, images.length])

  const retryImage = useCallback(
    (image: ImageInfo) => {
      setCachedImages((prev) => {
        return {
          ...prev,
          [image.url]: {
            ...prev[image.url]!,
            status: 'loading',
          },
        }
      })
      fetchImage(image)
    },
    [fetchImage],
  )

  const previousHotkeyRef = useRef<HotkeyRegistrationHandle | null>(null)
  const nextHotkeyRef = useRef<HotkeyRegistrationHandle | null>(null)
  const handlePrevious = useEffectEvent(prevImage)
  const handleNext = useEffectEvent(nextImage)

  useEffect(() => {
    const target = previewRef.current
    if (!target) return
    // React hotkeys run at document, beyond DialogPopup's arrow propagation boundary.
    const manager = getHotkeyManager()
    const previousHotkey = manager.register('ArrowLeft', () => handlePrevious(), {
      target,
      enabled: false,
      requireReset: true,
    })
    const nextHotkey = manager.register('ArrowRight', () => handleNext(), {
      target,
      enabled: false,
      requireReset: true,
    })
    previousHotkeyRef.current = previousHotkey
    nextHotkeyRef.current = nextHotkey
    return () => {
      previousHotkey.unregister()
      nextHotkey.unregister()
      previousHotkeyRef.current = null
      nextHotkeyRef.current = null
    }
  }, [])

  useEffect(() => {
    previousHotkeyRef.current?.setOptions({ enabled: currentIndex > 0 })
    nextHotkeyRef.current?.setOptions({ enabled: currentIndex < images.length - 1 })
  }, [currentIndex, images.length])

  return (
    <>
      <DialogBackdrop
        forceRender
        className="bg-background-overlay-fullscreen backdrop-blur-[6px]"
      />
      <DialogPopup
        ref={previewRef}
        aria-label={currentImage!.name.trim() || t(($) => $['common.preview'], { ns: 'workflow' })}
        className="image-previewer fixed inset-0 flex h-dvh w-screen items-center justify-center overflow-hidden p-5 pb-4"
      >
        <div className="absolute inset-e-6 top-6 z-10 flex cursor-pointer flex-col items-center gap-y-1">
          <IconButton
            variant="tertiary"
            size="xl"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            onClick={onClose}
          >
            <span aria-hidden className="i-ri-close-line size-5" />
          </IconButton>
          <Kbd>{formatForDisplay('Escape')}</Kbd>
        </div>
        {cachedImages[currentImage!.url]!.status === 'loading' && (
          <LoadingPlaceholder className="h-full" />
        )}
        {cachedImages[currentImage!.url]!.status === 'error' && (
          <div className="flex max-w-sm flex-col items-center gap-y-2 system-sm-regular text-text-tertiary">
            <span>{`Failed to load image: ${currentImage!.url}. Please try again.`}</span>
            <IconButton
              variant="secondary"
              size="xl"
              aria-label={t(($) => $['operation.retry'], { ns: 'common' })}
              onClick={() => retryImage(currentImage!)}
              className="rounded-full"
            >
              <span aria-hidden className="i-ri-refresh-line size-5" />
            </IconButton>
          </div>
        )}
        {cachedImages[currentImage!.url]!.status === 'loaded' && (
          <div className="flex size-full flex-col items-center justify-center gap-y-2">
            <img
              alt={currentImage!.name}
              src={cachedImages[currentImage!.url]!.blobUrl}
              className="max-h-[calc(100%-2.5rem)] max-w-full object-contain shadow-lg ring-8 ring-effects-image-frame backdrop-blur-[5px]"
            />
            <div className="flex shrink-0 gap-x-2 pt-3 pb-1 system-sm-regular text-text-tertiary">
              <span>{currentImage!.name}</span>
              <span>·</span>
              <span>{`${cachedImages[currentImage!.url]!.width} ×  ${cachedImages[currentImage!.url]!.height}`}</span>
              <span>·</span>
              <span>{formatFileSize(currentImage!.size)}</span>
            </div>
          </div>
        )}
        <IconButton
          variant="secondary"
          size="xl"
          aria-label={t(($) => $['pagination.previous'], { ns: 'common' })}
          onClick={prevImage}
          className="absolute inset-s-8 top-1/2 z-10 -translate-y-1/2 rounded-full"
          disabled={currentIndex === 0}
        >
          <span aria-hidden className="i-ri-arrow-left-line size-5" />
        </IconButton>
        <IconButton
          variant="secondary"
          size="xl"
          aria-label={t(($) => $['pagination.next'], { ns: 'common' })}
          onClick={nextImage}
          className="absolute inset-e-8 top-1/2 z-10 -translate-y-1/2 rounded-full"
          disabled={currentIndex === images.length - 1}
        >
          <span aria-hidden className="i-ri-arrow-right-line size-5" />
        </IconButton>
      </DialogPopup>
    </>
  )
}

function ImagePreviewer({ open = true, images, initialIndex = 0, onClose }: ImagePreviewerProps) {
  const [retained, setRetained] = useState<{ images: ImageInfo[]; initialIndex: number }>(() =>
    images.length > 0 ? { images, initialIndex } : { images: [], initialIndex: 0 },
  )
  if (
    open &&
    images.length > 0 &&
    (!isSameImageList(images, retained.images) || initialIndex !== retained.initialIndex)
  ) {
    setRetained({ images, initialIndex })
  }

  const activeImages = images.length > 0 ? images : retained.images
  const activeInitialIndex = images.length > 0 ? initialIndex : retained.initialIndex

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) setRetained({ images: [], initialIndex: 0 })
      }}
      disablePointerDismissal
    >
      <DialogPortal>
        {activeImages.length > 0 && (
          <ImagePreviewerContent
            images={activeImages}
            initialIndex={activeInitialIndex}
            onClose={onClose}
          />
        )}
      </DialogPortal>
    </Dialog>
  )
}

export default ImagePreviewer
