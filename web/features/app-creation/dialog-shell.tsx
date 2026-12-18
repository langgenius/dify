'use client'

import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useDifyBuilderEnabled } from '@/features/dify-builder/use-enabled'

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
  const legacyLayout = !useDifyBuilderEnabled()
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const closeIcon = (
    <span
      aria-hidden
      className="i-ri-close-large-line size-3.5 text-components-button-tertiary-text"
    />
  )
  const closeButton = legacyLayout ? (
    <DialogClose
      aria-label={closeLabel}
      className="absolute inset-e-3 top-3 z-50 flex h-9 w-9 items-center justify-center rounded-[10px] bg-components-button-tertiary-bg hover:bg-components-button-tertiary-bg-hover"
    >
      {closeIcon}
    </DialogClose>
  ) : (
    <DialogClose
      render={
        <IconButton
          aria-label={closeLabel}
          variant="tertiary"
          size="xl"
          className="absolute inset-e-3 top-3"
        >
          {closeIcon}
        </IconButton>
      }
    />
  )

  return (
    <Dialog {...rootProps}>
      <DialogPortal>
        <DialogBackdrop className="bg-background-overlay-backdrop backdrop-blur-[6px]" />
        <DialogPopup className="fixed inset-s-0 top-0 h-screen w-screen overflow-hidden overscroll-contain p-4">
          <div
            className={cn(
              'size-full rounded-2xl bg-background-default-subtle',
              legacyLayout
                ? 'border border-effects-highlight'
                : 'overflow-hidden inset-ring inset-ring-effects-highlight',
            )}
          >
            <div className="relative h-full overflow-hidden">
              {title !== undefined && <DialogTitle className="sr-only">{title}</DialogTitle>}
              {legacyLayout && closeButton}
              <Suspense fallback={<LoadingPlaceholder className="h-full" />}>{children}</Suspense>
              {!legacyLayout && closeButton}
            </div>
          </div>
        </DialogPopup>
      </DialogPortal>
    </Dialog>
  )
}
