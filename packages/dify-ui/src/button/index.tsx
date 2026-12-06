'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { Button as BaseButton } from '@base-ui/react/button'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { focusRingClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'

/**
 * Returns the class names of `Button` for a variant, size, and tone, so a link can share the
 * button's look without button semantics.
 */
const buttonVariants = cva(
  [
    focusRingClassName,
    'inline-flex items-center justify-center overflow-hidden whitespace-nowrap data-disabled:cursor-not-allowed',
  ],
  {
    variants: {
      variant: {
        primary: [
          'bg-components-button-primary-bg text-components-button-primary-text shadow-primary-button inset-ring-[0.5px] inset-ring-components-button-primary-border',
          'hover:bg-components-button-primary-bg-hover hover:shadow-xs hover:shadow-shadow-shadow-3 hover:inset-ring-components-button-primary-border-hover',
          // The fill is the focus ring's color, so a band of the text color separates the two.
          // It sits inside the ring so the indicator does not grow and get clipped by a container.
          // oxlint-disable-next-line dify/no-focus-ring -- Primary button paints a 1px inner contrast separator inside the outer 2px outline.
          'focus-visible:inset-ring-1 focus-visible:inset-ring-components-button-primary-text',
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
      /**
       * The height, padding, and type scale of the button.
       * @default 'medium'
       */
      size: {
        small: 'h-6 gap-1 rounded-md px-2.25 text-xs font-medium',
        medium: 'h-8 gap-1 rounded-lg px-3.5 text-[13px] leading-4 font-medium',
        large: 'h-9 gap-1.5 rounded-[10px] px-4 text-sm font-semibold',
      },
      tone: {
        default: '',
        destructive: '',
      },
    },
    compoundVariants: [
      {
        variant: 'primary',
        size: 'small',
        class: 'gap-0.75 px-2',
      },
      {
        variant: 'primary',
        tone: 'destructive',
        class: [
          'bg-components-button-destructive-primary-bg text-components-button-destructive-primary-text inset-ring-components-button-destructive-primary-border',
          'hover:bg-components-button-destructive-primary-bg-hover hover:inset-ring-components-button-destructive-primary-border-hover',
          // oxlint-disable-next-line dify/no-focus-ring -- Destructive primary button recolors the 1px inner contrast separator inside the outer 2px outline.
          'focus-visible:inset-ring-components-button-destructive-primary-text',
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
