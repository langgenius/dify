import type { RefObject } from 'react'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { getHotkeyManager } from '@tanstack/react-hotkeys'
import { noop } from 'es-toolkit/function'
import { useEffect, useEffectEvent, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { basePath } from '@/utils/var'
import { PdfHighlighter, PdfLoader } from './pdf-highlighter-adapter'
import { PdfPreviewError } from './pdf-preview-error'

type PdfPreviewProps = {
  url: string
  popupRef: RefObject<HTMLDivElement | null>
}

const previewControlButtonClassName =
  'border border-white/15 bg-black/75 text-text-primary-on-surface backdrop-blur-sm hover:border-white/30 hover:bg-black/90 hover:text-text-primary-on-surface'

export function PdfPreview({ url, popupRef }: PdfPreviewProps) {
  const { t } = useTranslation(['common'])
  const [scale, setScale] = useState(1)
  // PdfLoader only reloads when `url` changes, so retrying a failed load means
  // remounting it via this key.
  const [loadAttempt, setLoadAttempt] = useState(0)

  const zoomIn = () => {
    setScale((prevScale) => Math.min(prevScale * 1.2, 15))
  }

  const zoomOut = () => {
    setScale((prevScale) => Math.max(prevScale / 1.2, 0.5))
  }

  const handleZoomIn = useEffectEvent(zoomIn)
  const handleZoomOut = useEffectEvent(zoomOut)

  useEffect(() => {
    const target = popupRef.current
    if (!target) return
    // React hotkeys run at document, beyond DialogPopup's arrow propagation boundary.
    const manager = getHotkeyManager()
    const zoomInHotkey = manager.register(
      'ArrowUp',
      (event) => {
        if (event.defaultPrevented || event.isComposing) return
        event.preventDefault()
        event.stopPropagation()
        handleZoomIn()
      },
      {
        target,
        ignoreInputs: true,
        preventDefault: false,
        stopPropagation: false,
      },
    )
    const zoomOutHotkey = manager.register(
      'ArrowDown',
      (event) => {
        if (event.defaultPrevented || event.isComposing) return
        event.preventDefault()
        event.stopPropagation()
        handleZoomOut()
      },
      {
        target,
        ignoreInputs: true,
        preventDefault: false,
        stopPropagation: false,
      },
    )
    return () => {
      zoomInHotkey.unregister()
      zoomOutHotkey.unregister()
    }
  }, [popupRef])

  const zoomOutLabel = t(($) => $['operation.zoomOut'], { ns: 'common' })
  const zoomInLabel = t(($) => $['operation.zoomIn'], { ns: 'common' })

  return (
    <>
      <div
        tabIndex={-1}
        className="h-[95vh] max-h-full w-screen max-w-full overflow-hidden"
        style={{
          transform: `scale(${scale})`,
          transformOrigin: 'center',
          scrollbarWidth: 'none',
          msOverflowStyle: 'none',
        }}
      >
        <PdfLoader
          key={loadAttempt}
          errorMessage={
            <PdfPreviewError
              variant="overlay"
              onRetry={() => setLoadAttempt((attempt) => attempt + 1)}
            />
          }
          workerSrc={`${basePath}/pdf.worker.min.mjs`}
          url={url}
          beforeLoad={<LoadingPlaceholder className="h-64" />}
        >
          {(pdfDocument) => {
            return (
              <PdfHighlighter
                pdfDocument={pdfDocument}
                enableAreaSelection={(event) => event.altKey}
                scrollRef={noop}
                onScrollChange={noop}
                onSelectionFinished={() => null}
                highlightTransform={() => {
                  return <div />
                }}
                highlights={[]}
              />
            )
          }}
        </PdfLoader>
      </div>
      <div className="absolute inset-e-16 top-6 flex items-center gap-1.5">
        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton
                size="lg"
                aria-label={zoomOutLabel}
                className={previewControlButtonClassName}
                onClick={zoomOut}
              >
                <span aria-hidden className="i-ri-zoom-out-line size-4" />
              </IconButton>
            }
          />
          <TooltipContent>{zoomOutLabel}</TooltipContent>
        </Tooltip>
        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton
                size="lg"
                aria-label={zoomInLabel}
                className={previewControlButtonClassName}
                onClick={zoomIn}
              >
                <span aria-hidden className="i-ri-zoom-in-line size-4" />
              </IconButton>
            }
          />
          <TooltipContent>{zoomInLabel}</TooltipContent>
        </Tooltip>
      </div>
    </>
  )
}
