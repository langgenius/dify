'use client'

import type * as React from 'react'
import type { AccessibleName } from '../internal/accessible-name'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { Button as BaseButton } from '@base-ui/react/button'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import {
  sharedButtonDestructiveCompoundVariants,
  sharedButtonToneVariants,
  sharedButtonVariants,
} from '../internal/button-variants'
import { focusRingClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'

/**
 * Returns the class names of `IconButton` for a variant, size, and tone, so a link can share the
 * icon button's look without button semantics.
 */
const iconButtonVariants = cva(
  [
    focusRingClassName,
    'inline-flex touch-manipulation items-center justify-center select-none data-disabled:cursor-not-allowed',
  ],
  {
    variants: {
      variant: {
        default: [
          'text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary',
          'data-disabled:text-text-disabled data-disabled:hover:bg-transparent data-disabled:hover:text-text-disabled',
        ],
        ...sharedButtonVariants,
      },
      tone: sharedButtonToneVariants,
      /**
       * The square size of the button.
       * @default 'md'
       */
      size: {
        xs: 'size-4 rounded-sm p-0',
        sm: 'size-5 rounded-md',
        md: 'size-6 rounded-md p-0.5',
        lg: 'size-8 rounded-lg p-1.5',
        xl: 'size-9 rounded-lg p-2',
      },
    },
    compoundVariants: [
      {
        variant: 'default',
        tone: 'destructive',
        class: [
          'text-text-tertiary hover:bg-state-destructive-hover hover:text-text-destructive',
          'not-data-disabled:focus-visible:bg-state-destructive-hover not-data-disabled:focus-visible:text-text-destructive',
          'data-disabled:text-text-disabled data-disabled:hover:bg-transparent data-disabled:hover:text-text-disabled',
        ],
      },
      ...sharedButtonDestructiveCompoundVariants,
    ],
    defaultVariants: {
      variant: 'default',
      tone: 'default',
      size: 'md',
    },
  },
)

type IconButtonVariantProps = NonNullableVariantProps<typeof iconButtonVariants>
type AccentIconButtonVariant = 'secondary-accent' | 'ghost-accent'
type DestructiveCapableIconButtonVariant = Exclude<
  NonNullable<IconButtonVariantProps['variant']>,
  AccentIconButtonVariant
>

type IconButtonAppearanceProps =
  | {
      /**
       * The visual emphasis of the button.
       * The accent variants cannot be combined with `tone="destructive"`.
       * @default 'default'
       */
      variant?: DestructiveCapableIconButtonVariant | undefined
      /**
       * Whether the button represents a destructive action.
       * @default 'default'
       */
      tone?: NonNullable<IconButtonVariantProps['tone']> | undefined
    }
  | {
      variant: AccentIconButtonVariant
      tone?: 'default' | undefined
    }

type IconButtonProps = Omit<BaseButton.Props, 'aria-label' | 'aria-labelledby' | 'children'> &
  AccessibleName &
  Omit<IconButtonVariantProps, 'variant' | 'tone'> &
  IconButtonAppearanceProps & {
    /**
     * A single decorative icon element. Hide it from assistive technology with `aria-hidden`.
     */
    children: React.ReactElement
  }

/**
 * An icon-only command button that requires a single icon element and an accessible name.
 * Renders a `<button>` element.
 *
 * Requires `aria-label` or `aria-labelledby`.
 *
 * Upstream: [Base UI Button](https://base-ui.com/react/components/button)
 */
function IconButton({
  className,
  variant,
  tone,
  size,
  type = 'button',
  children,
  ...props
}: IconButtonProps) {
  return (
    <BaseButton
      type={type}
      className={(state) =>
        cn(iconButtonVariants({ variant, tone, size }), resolveClassName(className, state))
      }
      {...props}
    >
      {children}
    </BaseButton>
  )
}

export { IconButton, iconButtonVariants }

export type { IconButtonProps }
