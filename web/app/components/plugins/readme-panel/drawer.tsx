'use client'

import type { SheetProps } from '@langgenius/dify-ui/sheet'
import type { ReadmePanelState } from './store'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Sheet, SheetClose, SheetContent, SheetTitle } from '@langgenius/dify-ui/sheet'
import { useTranslation } from 'react-i18next'
import { ReadmePanelContent } from './content'

type ReadmeDrawerProps = Required<Pick<SheetProps, 'open' | 'onOpenChange'>> &
  Pick<SheetProps, 'onOpenChangeComplete'> & {
    detail: ReadmePanelState['detail']
    triggerId?: string
  }

export function ReadmeDrawer({
  detail,
  open,
  onOpenChange,
  onOpenChangeComplete,
  triggerId,
}: ReadmeDrawerProps) {
  const { t } = useTranslation(['common', 'plugin'])
  const title = t(($) => $['readmeInfo.title'], { ns: 'plugin' })

  return (
    <Sheet
      open={open}
      onOpenChange={onOpenChange}
      onOpenChangeComplete={onOpenChangeComplete}
      triggerId={triggerId}
    >
      <SheetContent side="start" className="w-150">
        <ReadmePanelContent
          detail={detail}
          title={
            <>
              <SheetTitle className="sr-only">{title}</SheetTitle>
              <span
                aria-hidden="true"
                className="truncate text-xs font-medium text-text-tertiary uppercase"
              >
                {title}
              </span>
            </>
          }
          closeButton={
            <SheetClose
              render={
                <IconButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} size="lg">
                  <span aria-hidden="true" className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
          }
        />
      </SheetContent>
    </Sheet>
  )
}
