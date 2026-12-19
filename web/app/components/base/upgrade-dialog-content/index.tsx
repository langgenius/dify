'use client'

import type { DialogContentProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogContent, DialogDescription, DialogTitle } from '@langgenius/dify-ui/dialog'
import styles from './style.module.css'

export type UpgradeDialogContentProps = Omit<
  DialogContentProps,
  'title' | 'children' | 'className'
> & {
  className?: string
  iconClassName?: string
  title: ReactNode
  description: ReactNode
  children?: ReactNode
  footer: ReactNode
}

export function UpgradeDialogContent({
  className,
  iconClassName,
  title,
  description,
  children,
  footer,
  ...props
}: UpgradeDialogContentProps) {
  return (
    <DialogContent className={cn(styles.surface, 'w-120 overflow-hidden', className)} {...props}>
      <div className="relative">
        <div
          aria-hidden
          className={cn(styles.heroOverlay, 'pointer-events-none absolute inset-0')}
        />
        <div className="px-8 pt-8">
          {iconClassName && (
            <div
              className={cn(
                styles.icon,
                'flex size-12 items-center justify-center rounded-xl shadow-lg backdrop-blur-[5px]',
              )}
            >
              <span
                aria-hidden
                className={cn(iconClassName, 'size-6 text-text-primary-on-surface')}
              />
            </div>
          )}
          <div className="mt-6 space-y-2">
            <DialogTitle
              // oxlint-disable-next-line shadcn/no-restyle -- Upgrade hero keeps its marketing title type.
              className={cn(styles.highlight, 'title-3xl-semi-bold')}
            >
              {title}
            </DialogTitle>
            <DialogDescription
              // oxlint-disable-next-line shadcn/no-restyle -- Upgrade hero keeps its marketing body type.
              className="text-sm/5 text-text-tertiary"
            >
              {description}
            </DialogDescription>
          </div>
          {children}
        </div>
      </div>

      <div className="mt-10 mb-8 flex justify-end space-x-2 px-8">{footer}</div>
    </DialogContent>
  )
}
