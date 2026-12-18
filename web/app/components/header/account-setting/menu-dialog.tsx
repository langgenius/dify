import type { ReactNode } from 'react'
import {
  Dialog,
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogViewport,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useTranslation } from 'react-i18next'

type MenuDialogProps = {
  open?: boolean
  children: ReactNode
  title: string
  onClose: () => void
}

const MenuDialog = ({ open = true, children, title, onClose }: MenuDialogProps) => {
  const { t } = useTranslation(['common'])

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
    >
      <DialogPortal>
        <DialogBackdrop className="bg-transparent" />
        <DialogViewport>
          <DialogPopup className="pointer-events-none isolate h-full w-full transition-opacity duration-150 data-ending-style:opacity-0 data-starting-style:opacity-0 motion-reduce:transition-none">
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
    </Dialog>
  )
}

export default MenuDialog
