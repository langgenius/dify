'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import type { SkeletonProps } from '../skeleton'
import { Switch as BaseSwitch } from '@base-ui/react/switch'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { checkedControlFocusClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'
import { Skeleton } from '../skeleton'

const switchRootVariants = cva(
  [
    'group relative inline-flex shrink-0 touch-manipulation items-center transition-colors duration-200 ease-in-out motion-reduce:transition-none',
    checkedControlFocusClassName,
    'bg-components-toggle-bg-unchecked hover:bg-components-toggle-bg-unchecked-hover data-checked:bg-components-toggle-bg data-checked:hover:bg-components-toggle-bg-hover',
    'data-readonly:not-data-disabled:cursor-default data-readonly:not-data-disabled:hover:bg-components-toggle-bg-unchecked data-readonly:not-data-disabled:data-checked:hover:bg-components-toggle-bg',
    'data-disabled:cursor-not-allowed data-disabled:bg-components-toggle-bg-unchecked-disabled data-disabled:hover:bg-components-toggle-bg-unchecked-disabled data-disabled:data-checked:bg-components-toggle-bg-disabled data-disabled:data-checked:hover:bg-components-toggle-bg-disabled',
  ],
  {
    variants: {
      /**
       * The size of the switch.
       * @default 'md'
       */
      size: {
        xs: 'h-2.5 w-3.5 rounded-xs p-0.5',
        sm: 'h-3 w-5 rounded-[3.5px] p-0.5',
        md: 'h-4 w-7 rounded-[5px] p-0.5',
        lg: 'h-5 w-9 rounded-md p-0.75',
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

const switchThumbVariants = cva(
  'block bg-components-toggle-knob shadow-sm transition-transform duration-200 ease-in-out group-hover:bg-components-toggle-knob-hover group-hover:shadow-md group-data-disabled:bg-components-toggle-knob-disabled group-data-disabled:shadow-none group-data-readonly:group-not-data-disabled:bg-components-toggle-knob group-data-readonly:group-not-data-disabled:shadow-sm motion-reduce:transition-none',
  {
    variants: {
      size: {
        xs: 'h-1.5 w-1 rounded-[1px] data-checked:translate-x-1.5 data-checked:[&:dir(rtl)]:-translate-x-1.5',
        sm: 'h-2 w-1.75 rounded-xs data-checked:translate-x-2.25 data-checked:[&:dir(rtl)]:-translate-x-2.25',
        md: 'h-3 w-2.5 rounded-[3px] data-checked:translate-x-3.5 data-checked:[&:dir(rtl)]:-translate-x-3.5',
        lg: 'size-3.5 rounded-sm data-checked:translate-x-4 data-checked:[&:dir(rtl)]:-translate-x-4',
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

const switchSpinnerVariants = cva(
  'absolute top-1/2 -translate-x-1/2 -translate-y-1/2 [&:dir(rtl)]:translate-x-1/2',
  {
    variants: {
      size: {
        md: 'inset-s-[calc(50%+6px)] size-2 group-data-checked:inset-s-[calc(50%-6px)]',
        lg: 'inset-s-[calc(50%+8px)] size-2.5 group-data-checked:inset-s-[calc(50%-8px)]',
      },
    },
  },
)

type ControlledSwitchProps = Required<Pick<BaseSwitch.Root.Props, 'checked'>> & {
  defaultChecked?: never
}

type UncontrolledSwitchProps = Pick<BaseSwitch.Root.Props, 'defaultChecked'> & {
  checked?: never
}

type SwitchControlProps = ControlledSwitchProps | UncontrolledSwitchProps

type SwitchChangeEventReason = BaseSwitch.Root.ChangeEventReason
type SwitchChangeEventDetails = BaseSwitch.Root.ChangeEventDetails
type SwitchProps = Omit<BaseSwitch.Root.Props, 'checked' | 'children' | 'defaultChecked' | 'size'> &
  NonNullableVariantProps<typeof switchRootVariants> &
  SwitchControlProps & {
    /**
     * Whether the switch shows a pending state.
     * Disables interaction and sets `aria-busy`; a spinner shows at the `md` and `lg` sizes.
     * @default false
     */
    loading?: boolean
  }

/**
 * A toggle switch control supporting controlled, uncontrolled, and loading states.
 * Renders a `<span>` element and a hidden `<input>` beside.
 *
 * Pair with a visible `FieldLabel` or `<label>`; setting `loading` disables interaction, sets
 * `aria-busy`, and shows a spinner at `md` and `lg` sizes.
 *
 * Upstream: [Base UI Switch](https://base-ui.com/react/components/switch)
 */
function Switch({
  checked,
  size = 'md',
  disabled,
  loading = false,
  className,
  ...props
}: SwitchProps) {
  const isDisabled = disabled || loading

  return (
    <BaseSwitch.Root
      checked={checked}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      className={(state) => cn(switchRootVariants({ size }), resolveClassName(className, state))}
      {...props}
    >
      <BaseSwitch.Thumb className={switchThumbVariants({ size })} />
      {loading && (size === 'md' || size === 'lg') ? (
        <span className={switchSpinnerVariants({ size })} aria-hidden="true">
          <i className="i-dify-ui-ri-loader-2-line size-full animate-spin text-text-tertiary motion-reduce:animate-none" />
        </span>
      ) : null}
    </BaseSwitch.Root>
  )
}

const switchSkeletonVariants = cva('', {
  variants: {
    /**
     * The size of the switch the skeleton stands in for.
     * @default 'md'
     */
    size: {
      xs: 'h-2.5 w-3.5 rounded-xs',
      sm: 'h-3 w-5 rounded-[3.5px]',
      md: 'h-4 w-7 rounded-[5px]',
      lg: 'h-5 w-9 rounded-md',
    },
  },
  defaultVariants: {
    size: 'md',
  },
})

type SwitchSkeletonProps = SkeletonProps & NonNullableVariantProps<typeof switchSkeletonVariants>

/**
 * A loading placeholder in the shape of a switch, hidden from assistive technology.
 * Renders a `<span>` element.
 */
function SwitchSkeleton({ size = 'md', className, ...props }: SwitchSkeletonProps) {
  return <Skeleton {...props} className={cn(switchSkeletonVariants({ size }), className)} />
}

export { Switch, SwitchSkeleton }

export type { SwitchChangeEventDetails, SwitchChangeEventReason, SwitchProps, SwitchSkeletonProps }
