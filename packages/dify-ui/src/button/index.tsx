'use client'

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
 * Returns the class names of `Button` for a variant, size, and tone, so a link can share the
 * button's look without button semantics.
 */
const buttonVariants = cva(
  [
    focusRingClassName,
    'inline-flex touch-manipulation items-center justify-center overflow-hidden whitespace-nowrap select-none data-disabled:cursor-not-allowed',
  ],
  {
    variants: {
      variant: sharedButtonVariants,
      /**
       * The height, padding, and type scale of the button.
       * @default 'medium'
       */
      size: {
        small: 'h-6 gap-1 rounded-md px-2.25 text-xs font-medium',
        medium: 'h-8 gap-1 rounded-lg px-3.5 text-[13px] leading-4 font-medium',
        large: 'h-9 gap-1.5 rounded-[10px] px-4 text-sm font-semibold',
      },
      tone: sharedButtonToneVariants,
    },
    compoundVariants: [
      {
        variant: 'primary',
        size: 'small',
        class: 'gap-0.75 px-2',
      },
      ...sharedButtonDestructiveCompoundVariants,
    ],
    defaultVariants: {
      variant: 'secondary',
      size: 'medium',
      tone: 'default',
    },
  },
)

type ButtonVariantProps = NonNullableVariantProps<typeof buttonVariants>
type AccentButtonVariant = 'secondary-accent' | 'ghost-accent'
type DestructiveCapableButtonVariant = Exclude<
  NonNullable<ButtonVariantProps['variant']>,
  AccentButtonVariant
>

type ButtonAppearanceProps =
  | {
      /**
       * The visual emphasis of the button.
       * The accent variants cannot be combined with `tone="destructive"`.
       * @default 'secondary'
       */
      variant?: DestructiveCapableButtonVariant | undefined
      /**
       * Whether the button represents a destructive action.
       * @default 'default'
       */
      tone?: NonNullable<ButtonVariantProps['tone']> | undefined
    }
  | {
      variant: AccentButtonVariant
      tone?: 'default' | undefined
    }

type ButtonProps = BaseButton.Props &
  Omit<ButtonVariantProps, 'variant' | 'tone'> &
  ButtonAppearanceProps & {
    /**
     * Marks an action as pending, blocks activation, and keeps the button focusable by default.
     * Keep a non-empty visible label. If that label changes while loading, give it a stable ID and
     * reference it with `aria-labelledby` so it remains the explicit accessible name.
     */
    loading?: boolean
  }

/**
 * A styled button that triggers an action.
 * Renders a `<button>` element.
 *
 * Setting `loading` disables activation and keeps the button focusable by default.
 *
 * Upstream: [Base UI Button](https://base-ui.com/react/components/button)
 */
function Button({
  className,
  variant,
  size,
  tone,
  loading,
  disabled,
  focusableWhenDisabled,
  type = 'button',
  children,
  ...props
}: ButtonProps) {
  return (
    <BaseButton
      type={type}
      className={(state) =>
        cn(buttonVariants({ variant, size, tone, className: resolveClassName(className, state) }))
      }
      disabled={disabled || loading}
      focusableWhenDisabled={focusableWhenDisabled ?? loading}
      {...props}
    >
      {children}
      {loading && (
        <i
          className="i-dify-ui-ri-loader-2-line size-3 animate-spin motion-reduce:animate-none"
          aria-hidden="true"
        />
      )}
    </BaseButton>
  )
}

export { Button, buttonVariants }

export type { ButtonProps }
