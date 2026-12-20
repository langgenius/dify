'use client'

import type { IconButtonProps } from '../icon-button'
import type { DistributiveOmit } from '../internal/distributive-omit'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { Input as BaseInput } from '@base-ui/react/input'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { IconButton } from '../icon-button'
import { textControlRadiusBySize } from '../internal/form-control'
import { inputGroupInputVariants, InputGroupSizeContext } from '../internal/input-group-input'
import { resolveClassName } from '../internal/resolve-class-name'

const interactiveElementSelector =
  'button,a[href],[role="button"],[role="link"],select,[tabindex]:not([tabindex="-1"]),input:not([type="hidden"]):not([disabled]),[contenteditable]:not([contenteditable="false"]),textarea:not([disabled])'

const inputGroupVariants = cva(
  [
    'flex w-full min-w-0 items-center gap-0.5 overflow-hidden border border-transparent bg-components-input-bg-normal outline-offset-0 outline-state-accent-solid',
    'has-[>input:enabled]:not-has-[>input:is(:focus,[readonly],[data-invalid])]:hover:border-components-input-border-hover has-[>input:enabled]:not-has-[>input:is(:focus,[readonly],[data-invalid])]:hover:bg-components-input-bg-hover',
    'has-[>input:focus]:outline-2 has-[>input:focus]:outline-solid has-[>input:focus]:not-has-[>input:is([readonly],[data-invalid])]:bg-components-input-bg-active',
    'has-[>input:enabled[data-invalid]]:border-components-input-border-destructive has-[>input:enabled[data-invalid]]:bg-components-input-bg-destructive',
    'has-[>input:disabled]:cursor-not-allowed has-[>input:disabled]:border-transparent has-[>input:disabled]:bg-components-input-bg-disabled has-[>input:disabled]:text-components-input-text-filled-disabled',
    'has-[>input:disabled]:[&>[data-align]]:cursor-not-allowed has-[>input:disabled]:[&>[data-align]]:text-components-input-text-filled-disabled',
    'has-[>input:enabled[readonly]]:cursor-default has-[>input:enabled[readonly]]:[&>[data-align]]:cursor-default',
  ],
  {
    variants: {
      /**
       * The size of the group and the input and addons inside it.
       * @default 'md'
       */
      size: {
        sm: [textControlRadiusBySize.sm, 'min-h-6 px-1.25'],
        md: [textControlRadiusBySize.md, 'min-h-8 px-2'],
        lg: [textControlRadiusBySize.lg, 'min-h-9 px-2.5'],
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type InputGroupSize = NonNullable<NonNullableVariantProps<typeof inputGroupVariants>['size']>

type InputGroupProps = React.ComponentProps<'div'> &
  NonNullableVariantProps<typeof inputGroupVariants>

/**
 * A compound text-input container for composing an input with prefix, suffix, or action add-ons.
 * Renders a `<div>` element.
 *
 * Place the direct `InputGroupInput` before direct `InputGroupAddon` children in the DOM and use
 * `align` for visual placement.
 *
 * Upstream: [Base UI Input](https://base-ui.com/react/components/input)
 */
function InputGroup({ className, onMouseDown, size = 'md', ...props }: InputGroupProps) {
  return (
    <InputGroupSizeContext value={size}>
      {/* oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- The handler extends the native input's pointer target; keyboard users reach the input directly. */}
      <div
        {...props}
        className={cn(inputGroupVariants({ size }), className)}
        onMouseDown={(event) => {
          onMouseDown?.(event)
          if (event.defaultPrevented || event.button !== 0) return

          const eventPath = event.nativeEvent.composedPath()
          if (!eventPath.includes(event.currentTarget)) return

          const target = eventPath[0]
          const ElementConstructor = event.currentTarget.ownerDocument.defaultView?.Element
          if (!ElementConstructor || !(target instanceof ElementConstructor)) return
          if (target !== event.currentTarget && target.closest(interactiveElementSelector)) return

          const input = event.currentTarget.querySelector<HTMLInputElement>(':scope > input')
          if (!input || input.disabled) return

          event.preventDefault()
          input.focus()
        }}
      />
    </InputGroupSizeContext>
  )
}

type InputGroupInputProps = Omit<BaseInput.Props, 'render' | 'size'>

function InputGroupInput({ className, ...props }: InputGroupInputProps) {
  const size = React.use(InputGroupSizeContext)
  return (
    <BaseInput
      {...props}
      className={(state) =>
        cn(inputGroupInputVariants({ size }), resolveClassName(className, state))
      }
    />
  )
}

const inputGroupAddonVariants = cva(
  'flex shrink-0 cursor-text items-center self-stretch text-text-secondary select-none',
  {
    variants: {
      /**
       * Which side of the input the add-on is shown on, independent of its DOM order.
       * @default 'inline-start'
       */
      align: {
        'inline-start': 'order-first',
        'inline-end': 'order-last',
      },
      size: {
        sm: 'system-xs-regular [&>[aria-hidden=true]]:size-3.5',
        md: 'system-sm-regular',
        lg: 'system-md-regular',
      } satisfies Record<InputGroupSize, string>,
    },
    defaultVariants: {
      align: 'inline-start',
      size: 'md',
    },
  },
)

type InputGroupAddonProps = React.ComponentProps<'div'> &
  Omit<NonNullableVariantProps<typeof inputGroupAddonVariants>, 'size'>

/**
 * A prefix or suffix beside the input, such as an icon, text, or button; pressing its
 * non-interactive content focuses the input. Its spacing, type scale and icon size follow the
 * group's `size`.
 * Renders a `<div>` element.
 */
function InputGroupAddon({ align = 'inline-start', className, ...props }: InputGroupAddonProps) {
  const size = React.use(InputGroupSizeContext)
  return (
    <div
      {...props}
      data-align={align}
      className={cn(inputGroupAddonVariants({ align, size }), className)}
    />
  )
}

const inputGroupButtonSizes = {
  sm: 'sm',
  md: 'sm',
  lg: 'md',
} as const satisfies Record<InputGroupSize, IconButtonProps['size']>

type InputGroupButtonProps = DistributiveOmit<IconButtonProps, 'size'>

/**
 * An `IconButton` inside an `InputGroupAddon` whose size follows the group's `size`. Size the icon
 * in its own class, as with `IconButton`.
 * Renders a `<button>` element.
 */
function InputGroupButton(props: InputGroupButtonProps) {
  const size = React.use(InputGroupSizeContext)
  return <IconButton {...props} size={inputGroupButtonSizes[size]} />
}

export { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput }
export type { InputGroupAddonProps, InputGroupButtonProps, InputGroupInputProps, InputGroupProps }
