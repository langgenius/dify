import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import {
  Dialog,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogViewport,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useTranslation } from 'react-i18next'

type FullscreenDialogProps = Omit<DialogProps, 'modal' | 'disablePointerDismissal'>

/**
 * Groups the parts of a full-screen dialog.
 */
export function FullscreenDialog(props: FullscreenDialogProps) {
  return <Dialog {...props} modal="trap-focus" disablePointerDismissal />
}

type FullscreenDialogContentProps = {
  /**
   * Names the surface for assistive technology.
   */
  title: string
  children: ReactNode
}

export function FullscreenDialogContent({ title, children }: FullscreenDialogContentProps) {
  const { t } = useTranslation(['common'])

  return (
    <DialogPortal>
      <DialogViewport>
        <DialogPopup className="pointer-events-none isolate h-full w-full scale-100 transition-opacity data-ending-style:scale-100 data-starting-style:scale-100">
          <DialogTitle className="sr-only">{title}</DialogTitle>
          <div className="pointer-events-auto absolute inset-e-6 top-6 z-10 flex shrink-0 flex-col items-center">
            <DialogClose
              render={
                <IconButton
                  variant="tertiary"
                  size="xl"
                  aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                >
                  <span aria-hidden className="i-ri-close-line size-5" />
                </IconButton>
              }
            />
            <div aria-hidden className="mt-1 system-2xs-medium-uppercase text-text-tertiary">
              ESC
            </div>
          </div>
          <div className="pointer-events-auto relative z-0 h-full w-full overflow-clip bg-background-sidenav-bg backdrop-blur-md">
            {children}
          </div>
        </DialogPopup>
      </DialogViewport>
    </DialogPortal>
  )
}
