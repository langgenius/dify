import type { FileEntity, FilePreviewKind } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { lazy, Suspense, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useObjectUrl } from '@/hooks/use-object-url'

const PdfPreview = lazy(() =>
  import('./pdf-preview').then((module) => ({ default: module.PdfPreview })),
)

type FilePreviewContentProps = {
  file: FileEntity
  kind: FilePreviewKind
}

function FilePreviewPopup({ file, kind }: FilePreviewContentProps) {
  const { t } = useTranslation(['common'])
  const popupRef = useRef<HTMLDivElement>(null)
  // Close stays last so it paints above the scaled PDF layer; focus it explicitly instead.
  const closeRef = useRef<HTMLButtonElement>(null)
  const [source] = useState(() => ({
    url: file.url || file.base64Url,
    blob: file.url || file.base64Url ? undefined : file.originalFile?.slice(),
  }))
  const objectUrl = useObjectUrl(source.blob)
  const url = source.url || objectUrl

  return (
    <>
      <DialogBackdrop forceRender className="bg-black/80" />
      <DialogPopup
        ref={popupRef}
        initialFocus={closeRef}
        className={cn(
          'fixed inset-0 flex h-dvh w-screen items-center justify-center overflow-hidden p-8',
          kind === 'pdf' && 'max-sm:p-0',
        )}
      >
        <DialogTitle className="sr-only">{file.name}</DialogTitle>
        {url && kind === 'audio' && (
          <audio controls title={file.name} autoPlay={false} preload="metadata">
            <source type="audio/mpeg" src={url} className="max-h-full max-w-full" />
            <track kind="captions" />
          </audio>
        )}
        {url && kind === 'video' && (
          <video controls title={file.name} autoPlay={false} preload="metadata">
            <source type="video/mp4" src={url} className="max-h-full max-w-full" />
            <track kind="captions" />
          </video>
        )}
        {url && kind === 'pdf' && (
          <Suspense fallback={<LoadingPlaceholder className="h-64" />}>
            <PdfPreview url={url} popupRef={popupRef} />
          </Suspense>
        )}
        <DialogClose
          render={
            <IconButton
              ref={closeRef}
              size="lg"
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
              className="absolute inset-e-6 top-6 border border-white/15 bg-black/75 text-text-primary-on-surface backdrop-blur-sm hover:border-white/30 hover:bg-black/90 hover:text-text-primary-on-surface"
            >
              <span className="i-ri-close-line size-4" aria-hidden />
            </IconButton>
          }
        />
      </DialogPopup>
    </>
  )
}

export function FilePreviewContent(props: FilePreviewContentProps) {
  return (
    <DialogPortal>
      <FilePreviewPopup {...props} />
    </DialogPortal>
  )
}
