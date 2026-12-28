'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { Input as BaseInput } from '@base-ui/react/input'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import {
  textControlClassName,
  textControlLineBySize,
  textControlRadiusBySize,
} from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

const inputVariants = cva(textControlClassName, {
  variants: {
    /**
     * The height, padding, corner radius, and type scale of the input.
     * @default 'md'
     */
    size: {
      sm: [textControlRadiusBySize.sm, textControlLineBySize.sm, 'px-2'],
      md: [textControlRadiusBySize.md, textControlLineBySize.md, 'px-3'],
      lg: [textControlRadiusBySize.lg, textControlLineBySize.lg, 'px-4'],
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
