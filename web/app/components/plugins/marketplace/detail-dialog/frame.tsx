import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogClose, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { isMarketplaceImagePreviewMessage } from './image-preview-message'

type ReplyToMarketplaceFrame = (data: unknown) => void

type MarketplaceDetailFrameProps = {
  /** Left out while the address is not known yet, which shows the loading state. */
  src: string | undefined
  title: string
  onMessage?: (data: unknown, reply: ReplyToMarketplaceFrame) => void
}

// The iframe load event can be delayed indefinitely on a stalled connection
// (and cross-origin load errors are not observable), so reveal the frame after
// this timeout instead of keeping the spinner up forever.
const LOADING_REVEAL_TIMEOUT_MS = 15_000

/** The dialog surface around a `MarketplaceDetailFrame`. The caller owns the `Dialog` root. */
export function MarketplaceDetailDialogSurface({ children }: { children: ReactNode }) {
  return (
    <DialogContent className="h-200 max-h-[calc(100dvh-3rem)] w-300 max-w-[calc(100vw-3rem)] overflow-hidden">
      {children}
    </DialogContent>
  )
}

/** One session with a Marketplace document. It starts over each time the dialog opens. */
export function MarketplaceDetailFrame({ src, title, onMessage }: MarketplaceDetailFrameProps) {
  const { t } = useTranslation(['common'])
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const [isLoading, setIsLoading] = useState(true)
  // Another document starts without the preview that the previous one had open.
  const [previewSrc, setPreviewSrc] = useState<string | null>(null)

  useEffect(() => {
    if (!src) return

    const timeout = window.setTimeout(() => setIsLoading(false), LOADING_REVEAL_TIMEOUT_MS)
    return () => window.clearTimeout(timeout)
  }, [src])

  const handleMessage = useEffectEvent((event: MessageEvent) => {
    // The document stays through the closing animation, when a second message must not act again.
    if (!src || !iframeRef.current?.closest('[data-open]')) return

    const marketplaceOrigin = new URL(src, window.location.href).origin
    if (event.source !== iframeRef.current.contentWindow || event.origin !== marketplaceOrigin)
      return

    if (isMarketplaceImagePreviewMessage(event.data)) {
      setPreviewSrc(event.data.open ? src : null)
      return
    }

    onMessage?.(event.data, (payload) => {
      iframeRef.current?.contentWindow?.postMessage(payload, marketplaceOrigin)
    })
  })

  useEffect(() => {
    const listener = (event: MessageEvent) => handleMessage(event)
    window.addEventListener('message', listener)
    return () => window.removeEventListener('message', listener)
  }, [])

  return (
    <>
      <DialogTitle className="sr-only">{title}</DialogTitle>
      {isLoading && <LoadingPlaceholder className="absolute inset-0 bg-background-default" />}
      {src && (
        <iframe
          ref={iframeRef}
          // While loading, remove the invisible frame from focus, pointer,
          // and accessibility interaction until its content is presentable.
          // This also leaves the close button as the first control to focus on open.
          inert={isLoading}
          allow="clipboard-write"
          className={cn(
            'size-full border-0 bg-background-default transition-opacity',
            isLoading ? 'pointer-events-none opacity-0' : 'opacity-100',
          )}
          onLoad={() => setIsLoading(false)}
          referrerPolicy="strict-origin-when-cross-origin"
          src={src}
          title={title}
        />
      )}
      {/* The image preview lives inside a different document, so its
            backdrop cannot cover this host control through z-index. */}
      {previewSrc !== src && (
        <DialogClose
          render={
            <IconButton
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
              size="lg"
              className="absolute inset-e-5 top-5"
            >
              <span aria-hidden className="i-ri-close-line size-4" />
            </IconButton>
          }
        />
      )}
    </>
  )
}
