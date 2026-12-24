import type { KeyboardEvent, MouseEvent } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogClose, DialogPopup } from '@langgenius/dify-ui/dialog'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toast } from '@/app/notifications'
import { formatFileSize } from '@/utils/format'
import { LightboxAction, LightboxButton } from './button'
import { useLightboxContext } from './context'
import { copyImage, downloadImage, openImageInNewTab } from './image-file'
import { useImageZoom } from './use-image-zoom'

const PAN_STEP = 80
const PAGE_SHARE = 0.85

/** One open session. It unmounts with the portal, so every opening starts fitted. */
export function LightboxViewer() {
  const { t } = useTranslation(['common', 'workflow'])
  const direction = useDirection()
  const { items, index, setValue, close } = useLightboxContext()
  const popupRef = useRef<HTMLDivElement>(null)
  const pressedBlankRef = useRef(false)
  const [attempt, setAttempt] = useState(0)
  const [settled, setSettled] = useState<{
    imageKey: string
    size: { width: number; height: number } | null
  } | null>(null)

  const item = items[index]
  const previous = items[index - 1]
  const next = items[index + 1]
  const name = item?.name?.trim()
  const label = name || t(($) => $['common.preview'], { ns: 'workflow' })
  const imageKey = `${attempt}:${item?.value}:${item?.src}`
  const result = settled?.imageKey === imageKey ? settled : null
  const zoom = useImageZoom(popupRef, imageKey)
  const { scrollerRef, imageRef } = zoom

  const handleKeyDown = (event: KeyboardEvent) => {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return
    const goTo = (target: typeof item) => {
      if (target && !event.repeat)
        setValue(target.value, { reason: 'keyboard', event: event.nativeEvent })
    }
    const page = (scrollerRef.current?.clientHeight ?? 0) * PAGE_SHARE
    const commands: Record<string, () => void> = {
      '+': zoom.zoomIn,
      '=': zoom.zoomIn,
      '-': zoom.zoomOut,
      '0': zoom.reset,
      ArrowUp: () => zoom.pan('y', -PAN_STEP),
      ArrowDown: () => zoom.pan('y', PAN_STEP),
      PageUp: () => zoom.pan('y', -page),
      PageDown: () => zoom.pan('y', page),
      ArrowLeft: () => {
        if (!zoom.pan('x', -PAN_STEP)) goTo(direction === 'rtl' ? next : previous)
      },
      ArrowRight: () => {
        if (!zoom.pan('x', PAN_STEP)) goTo(direction === 'rtl' ? previous : next)
      },
    }
    const command = commands[event.key]
    if (!command) return
    event.preventDefault()
    command()
  }

  const handleBlankClick = (event: MouseEvent) => {
    // A drag that ends here started on the image, and the second click of a double click on the
    // trigger lands here too.
    if (event.target === event.currentTarget && pressedBlankRef.current && event.detail === 1)
      close()
  }

  const handleCopy = async (src: string) => {
    try {
      await copyImage(src)
      toast.success(t(($) => $['operation.imageCopied'], { ns: 'common' }))
    } catch (error) {
      console.error('Failed to copy image:', error)
      toast.error(t(($) => $['operation.imageCopyFailed'], { ns: 'common' }))
    }
  }

  const handleDownload = async (src: string) => {
    try {
      await downloadImage(src, name)
    } catch {
      toast.error(t(($) => $['operation.downloadFailed'], { ns: 'common' }))
    }
  }

  return (
    <DialogPopup
      ref={popupRef}
      // Focusing the first button would open its tooltip.
      initialFocus={popupRef}
      aria-label={label}
      className="fixed inset-0 h-dvh w-screen transition-opacity duration-150 data-ending-style:opacity-0 data-starting-style:opacity-0 motion-reduce:transition-none"
      onKeyDown={handleKeyDown}
      // React bubbles portal clicks to the card or row that holds the trigger.
      onClick={(event) => event.stopPropagation()}
    >
      {item && (
        <>
          {/* oxlint-disable-next-line jsx-a11y/no-static-element-interactions, jsx-a11y/click-events-have-key-events -- Pressing beside the image closes like a backdrop; Escape and the close button do the same. */}
          <div
            ref={scrollerRef}
            // Panning is physical, so scroll offsets must not mirror.
            dir="ltr"
            className={cn(
              'absolute inset-0 flex [scrollbar-width:none] overflow-auto overscroll-contain px-6 py-18',
              items.length > 1 && 'sm:px-20',
            )}
            onPointerDown={(event) => {
              pressedBlankRef.current = event.target === event.currentTarget
            }}
            onClick={handleBlankClick}
          >
            <img
              key={imageKey}
              ref={imageRef}
              src={item.src}
              alt={label}
              draggable={false}
              className={cn(
                'm-auto max-h-full max-w-full shrink-0 cursor-zoom-in select-none data-zoomed:max-h-none data-zoomed:max-w-none data-zoomed:cursor-zoom-out data-zoomed:active:cursor-grabbing',
                !result?.size && 'invisible',
              )}
              onLoad={({ currentTarget: { naturalWidth: width, naturalHeight: height } }) => {
                setSettled({ imageKey, size: { width, height } })
                zoom.openStrip()
                for (const neighbour of [previous, next])
                  if (neighbour) new Image().src = neighbour.src
              }}
              onError={() => setSettled({ imageKey, size: null })}
              {...zoom.imageHandlers}
            />
          </div>
          {!result && <LoadingPlaceholder className="pointer-events-none absolute inset-0" />}
          {result && !result.size && (
            <div
              role="alert"
              className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-3 px-20 text-center system-sm-regular text-text-secondary-on-surface"
            >
              {t(($) => $['lightbox.loadFailed'], { ns: 'common' })}
              <LightboxButton
                label={t(($) => $['operation.retry'], { ns: 'common' })}
                iconClassName="i-ri-refresh-line"
                className="pointer-events-auto"
                onClick={() => setAttempt((current) => current + 1)}
              />
            </div>
          )}
          {items.length > 1 && (
            <>
              <LightboxButton
                label={t(($) => $['lightbox.previous'], { ns: 'common' })}
                iconClassName="i-ri-arrow-left-line rtl:rotate-180"
                className="absolute inset-s-6 top-1/2 -translate-y-1/2 rounded-full"
                focusableWhenDisabled
                disabled={!previous}
                onClick={(event) =>
                  previous &&
                  setValue(previous.value, {
                    reason: 'previous-press',
                    event: event.nativeEvent,
                  })
                }
              />
              <LightboxButton
                label={t(($) => $['lightbox.next'], { ns: 'common' })}
                iconClassName="i-ri-arrow-right-line rtl:rotate-180"
                className="absolute inset-e-6 top-1/2 -translate-y-1/2 rounded-full"
                focusableWhenDisabled
                disabled={!next}
                onClick={(event) =>
                  next && setValue(next.value, { reason: 'next-press', event: event.nativeEvent })
                }
              />
            </>
          )}
          {(items.length > 1 || name) && (
            <div
              className={cn(
                'pointer-events-none absolute inset-x-6 bottom-6 flex justify-center transition-opacity motion-reduce:transition-none',
                zoom.isZoomed && 'opacity-0',
              )}
            >
              <div className="flex max-w-full items-center gap-2 rounded-lg border border-white/15 bg-black/75 px-3 py-1.5 system-sm-regular text-text-secondary-on-surface backdrop-blur-sm">
                {items.length > 1 && (
                  <span aria-live="polite" dir="ltr" className="shrink-0 tabular-nums">
                    {`${index + 1} / ${items.length}`}
                  </span>
                )}
                {name && <span className="min-w-0 truncate">{name}</span>}
                {name && result?.size && result.size.width > 0 && (
                  <span dir="ltr" className="shrink-0">
                    {`${result.size.width} × ${result.size.height}`}
                  </span>
                )}
                {!!item.size && item.size > 0 && (
                  <span className="shrink-0">{formatFileSize(item.size)}</span>
                )}
              </div>
            </div>
          )}
        </>
      )}
      <div className="absolute inset-e-6 top-6 flex items-center gap-1.5">
        {item && (
          <>
            <LightboxAction
              label={t(($) => $['operation.copyImage'], { ns: 'common' })}
              iconClassName="i-ri-file-copy-line"
              onClick={() => void handleCopy(item.src)}
            />
            <LightboxAction
              label={t(($) => $['operation.zoomOut'], { ns: 'common' })}
              iconClassName="i-ri-zoom-out-line"
              disabled={!zoom.isZoomed}
              onClick={zoom.zoomOut}
            />
            <LightboxAction
              label={t(($) => $['operation.zoomIn'], { ns: 'common' })}
              iconClassName="i-ri-zoom-in-line"
              disabled={!result?.size || !zoom.canZoomIn}
              onClick={zoom.zoomIn}
            />
            <LightboxAction
              label={t(($) => $['operation.download'], { ns: 'common' })}
              iconClassName="i-ri-download-cloud-2-line"
              onClick={() => void handleDownload(item.src)}
            />
            <LightboxAction
              label={t(($) => $['operation.openInNewTab'], { ns: 'common' })}
              iconClassName="i-ri-external-link-line"
              onClick={() => openImageInNewTab(item.src, label)}
            />
          </>
        )}
        <DialogClose
          render={
            <LightboxButton
              label={t(($) => $['operation.close'], { ns: 'common' })}
              iconClassName="i-ri-close-line"
            />
          }
        />
      </div>
    </DialogPopup>
  )
}
