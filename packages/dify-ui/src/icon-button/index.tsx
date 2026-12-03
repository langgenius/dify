'use client'

import type * as React from 'react'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { Button as BaseButton } from '@base-ui/react/button'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { focusRingClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'

const iconButtonVariants = cva(
  [focusRingClassName, 'inline-flex items-center justify-center data-disabled:cursor-not-allowed'],
  {
    variants: {
      variant: {
        default: [
          'text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary',
          'data-disabled:text-text-disabled data-disabled:hover:bg-transparent data-disabled:hover:text-text-disabled',
        ],
        primary: [
          'bg-components-button-primary-bg text-components-button-primary-text shadow-primary-button inset-ring-[0.5px] inset-ring-components-button-primary-border',
          'hover:bg-components-button-primary-bg-hover hover:shadow-xs hover:shadow-shadow-shadow-3 hover:inset-ring-components-button-primary-border-hover',
          'data-disabled:bg-components-button-primary-bg-disabled data-disabled:text-components-button-primary-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-primary-border-disabled',
        ],
        secondary: [
          'bg-components-button-secondary-bg text-components-button-secondary-text shadow-xs inset-ring-[0.5px] shadow-shadow-shadow-3 inset-ring-components-button-secondary-border backdrop-blur-[5px]',
          'hover:bg-components-button-secondary-bg-hover hover:inset-ring-components-button-secondary-border-hover',
          'data-disabled:bg-components-button-secondary-bg-disabled data-disabled:text-components-button-secondary-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-secondary-border-disabled data-disabled:backdrop-blur-xs',
        ],
        'secondary-accent': [
          'bg-components-button-secondary-bg text-components-button-secondary-accent-text shadow-xs inset-ring-[0.5px] shadow-shadow-shadow-3 inset-ring-components-button-secondary-border backdrop-blur-[5px]',
          'hover:bg-components-button-secondary-bg-hover hover:inset-ring-components-button-secondary-border-hover',
          'data-disabled:bg-components-button-secondary-bg-disabled data-disabled:text-components-button-secondary-accent-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-secondary-border-disabled data-disabled:backdrop-blur-xs',
        ],
        tertiary: [
          'bg-components-button-tertiary-bg text-components-button-tertiary-text',
          'hover:bg-components-button-tertiary-bg-hover',
          'data-disabled:bg-components-button-tertiary-bg-disabled data-disabled:text-components-button-tertiary-text-disabled',
        ],
        ghost: [
          'text-components-button-ghost-text',
          'hover:bg-components-button-ghost-bg-hover',
          'data-disabled:text-components-button-ghost-text-disabled',
        ],
        'ghost-accent': [
          'text-components-button-secondary-accent-text',
          'hover:bg-state-accent-hover',
          'data-disabled:text-components-button-secondary-accent-text-disabled',
        ],
      },
      tone: {
        default: '',
        destructive: '',
      },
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
      {
        variant: 'primary',
        tone: 'destructive',
        class: [
          'bg-components-button-destructive-primary-bg text-components-button-destructive-primary-text inset-ring-components-button-destructive-primary-border',
          'hover:bg-components-button-destructive-primary-bg-hover hover:inset-ring-components-button-destructive-primary-border-hover',
          'data-disabled:bg-components-button-destructive-primary-bg-disabled data-disabled:text-components-button-destructive-primary-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-destructive-primary-bg-disabled',
        ],
      },
      {
        variant: 'secondary',
        tone: 'destructive',
        class: [
          'bg-components-button-destructive-secondary-bg text-components-button-destructive-secondary-text inset-ring-components-button-destructive-secondary-border',
          'hover:bg-components-button-destructive-secondary-bg-hover hover:inset-ring-components-button-destructive-secondary-border-hover',
          'not-data-disabled:focus-visible:bg-components-button-destructive-secondary-bg-hover',
          'data-disabled:text-components-button-destructive-secondary-text-disabled',
        ],
      },
      {
        variant: 'tertiary',
        tone: 'destructive',
        class: [
          'bg-components-button-destructive-tertiary-bg text-components-button-destructive-tertiary-text',
          'hover:bg-components-button-destructive-tertiary-bg-hover',
          'data-disabled:bg-components-button-destructive-tertiary-bg-disabled data-disabled:text-components-button-destructive-tertiary-text-disabled',
        ],
      },
      {
        variant: 'ghost',
        tone: 'destructive',
        class: [
          'text-components-button-destructive-ghost-text',
          'hover:bg-components-button-destructive-ghost-bg-hover',
          'not-data-disabled:focus-visible:bg-components-button-destructive-ghost-bg-hover',
          'data-disabled:text-components-button-destructive-ghost-text-disabled',
        ],
      },
    ],
    defaultVariants: {
      variant: 'default',
      tone: 'default',
      size: 'md',
    },
  },
)

type AccessibleName =
  | {
      /**
       * Names the button for assistive technology.
       * Pass either this or `aria-labelledby`.
       */
      'aria-label': string
      'aria-labelledby'?: never
    }
  | {
      'aria-label'?: never
      /**
       * Identifies the element that names the button.
       * Pass either this or `aria-label`.
       */
      'aria-labelledby': string
    }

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
