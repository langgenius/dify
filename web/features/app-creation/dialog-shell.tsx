import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import {
  Dialog,
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'

type CreateAppDialogShellProps = Pick<
  DialogProps,
  'handle' | 'open' | 'onOpenChange' | 'actionsRef'
> & {
  children: ReactNode
  /** A visually hidden dialog title; omit it when the content renders its own `DialogTitle`. */
  title?: string
}

export function CreateAppDialogShell({ children, title, ...rootProps }: CreateAppDialogShellProps) {
  const { t } = useTranslation(['common'])
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const closeIcon = (
    <span
      aria-hidden
      className="i-ri-close-large-line size-3.5 text-components-button-tertiary-text"
    />
  )

  return (
    <Dialog {...rootProps}>
      <DialogPortal>
        <DialogBackdrop className="bg-background-overlay-backdrop backdrop-blur-[6px]" />
        <DialogPopup className="fixed inset-s-0 top-0 h-screen w-screen overflow-hidden overscroll-contain p-4">
          <div className="size-full rounded-2xl border border-effects-highlight bg-background-default-subtle">
            <div className="relative h-full overflow-hidden">
              {title !== undefined && <DialogTitle className="sr-only">{title}</DialogTitle>}
              <DialogClose
                aria-label={closeLabel}
                className="absolute inset-e-3 top-3 z-50 flex h-9 w-9 items-center justify-center rounded-[10px] bg-components-button-tertiary-bg hover:bg-components-button-tertiary-bg-hover"
              >
                {closeIcon}
              </DialogClose>
              <Suspense fallback={<LoadingPlaceholder className="h-full" />}>{children}</Suspense>
            </div>
          </div>
        </DialogPopup>
      </DialogPortal>
    </Dialog>
  )
}
