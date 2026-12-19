'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { Input as BaseInput } from '@base-ui/react/input'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { textControlClassName } from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

// Same size scale as `InputGroup` and `Textarea`; keep them aligned.
const inputVariants = cva(textControlClassName, {
  variants: {
    /**
     * The height, padding, corner radius, and type scale of the input.
     * @default 'md'
     */
    size: {
      sm: 'rounded-md px-2 py-0.75 system-xs-regular',
      md: 'rounded-lg px-3 py-1.75 system-sm-regular',
      lg: 'rounded-[10px] px-4 py-1.75 system-md-regular',
    },
  },
  defaultVariants: {
    size: 'md',
  },
})

type InputProps = Omit<BaseInput.Props, 'size'> & NonNullableVariantProps<typeof inputVariants>
type InputChangeEventReason = BaseInput.ChangeEventReason
type InputChangeEventDetails = BaseInput.ChangeEventDetails

/**
 * A standalone single-line text input that integrates with `Field`.
 * Renders an `<input>` element.
 *
 * Use `InputGroup` with `InputGroupInput` when the field needs a prefix, suffix, or inline action.
 *
 * Upstream: [Base UI Input](https://base-ui.com/react/components/input)
 */
function Input({ className, size = 'md', ...props }: InputProps) {
  return (
    <BaseInput
      className={(state) => cn(inputVariants({ size }), resolveClassName(className, state))}
      {...props}
    />
  )
}

export { Input }
export type { InputChangeEventDetails, InputChangeEventReason, InputProps }
