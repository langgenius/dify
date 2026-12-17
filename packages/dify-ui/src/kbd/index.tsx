'use client'

import type * as React from 'react'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'

const kbdVariants = cva(
  'pointer-events-none inline-flex h-4 min-w-4 shrink-0 items-center justify-center rounded-sm px-px font-sans system-kbd capitalize not-italic select-none',
  {
    variants: {
      /**
       * The background and text color of the key.
       * @default 'gray'
       */
      color: {
        gray: 'bg-components-kbd-bg-gray text-text-tertiary',
        white: 'bg-components-kbd-bg-white text-text-primary-on-surface',
      },
      /**
       * Whether the key is dimmed, such as for a shortcut that is currently unavailable.
       * @default false
       */
      disabled: {
        true: 'opacity-30',
        false: '',
      },
    },
    defaultVariants: {
      color: 'gray',
      disabled: false,
    },
  },
)

type KbdColor = NonNullable<NonNullableVariantProps<typeof kbdVariants>['color']>

type KbdProps = Omit<React.ComponentProps<'kbd'>, 'color'> &
  NonNullableVariantProps<typeof kbdVariants>

/**
 * Displays a single keyboard key or key-like token.
 * Renders a `<kbd>` element.
 */
function Kbd({ className, color, disabled, ...props }: KbdProps) {
  return (
    <kbd
      data-disabled={disabled ? '' : undefined}
      className={cn(kbdVariants({ color, disabled, className }))}
      {...props}
    />
  )
}

type KbdGroupProps = React.ComponentProps<'span'>

/**
 * Groups multiple `Kbd` elements inline without replacing their individual `<kbd>` semantics.
 * Renders a `<span>` element.
 */
function KbdGroup({ className, ...props }: KbdGroupProps) {
  return (
    <span
      className={cn('inline-flex shrink-0 items-center gap-0.5 align-middle', className)}
      {...props}
    />
  )
}

export { Kbd, KbdGroup }
export type { KbdColor, KbdGroupProps, KbdProps }
