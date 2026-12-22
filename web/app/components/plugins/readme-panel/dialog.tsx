'use client'
import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { ReadmePanelState } from './store'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useTranslation } from 'react-i18next'
import { ReadmePanelContent } from './content'

type ReadmeDialogProps = Required<Pick<DialogProps, 'open' | 'onOpenChange'>> &
  Pick<DialogProps, 'onOpenChangeComplete'> & {
    detail: ReadmePanelState['detail']
    triggerId?: string
  }

export function ReadmeDialog({
  detail,
  open,
  onOpenChange,
  onOpenChangeComplete,
  triggerId,
}: ReadmeDialogProps) {
  const { t } = useTranslation(['common', 'plugin'])
  const title = t(($) => $['readmeInfo.title'], { ns: 'plugin' })

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      onOpenChangeComplete={onOpenChangeComplete}
      triggerId={triggerId}
    >
      <DialogContent className="h-dvh w-200 overflow-hidden">
        <ReadmePanelContent
          detail={detail}
          title={
            <>
              <DialogTitle className="sr-only">{title}</DialogTitle>
              <span
                aria-hidden="true"
                className="truncate text-xs font-medium text-text-tertiary uppercase"
              >
                {title}
              </span>
            </>
          }
          closeButton={
            <DialogClose
              render={
                <IconButton
                  aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                  size="lg"
                  className="static"
                >
                  <span aria-hidden className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
          }
        />
      </DialogContent>
    </Dialog>
  )
}
