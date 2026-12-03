'use client'

import { Input as BaseInput } from '@base-ui/react/input'
import { cn } from '../cn'
import { textControlClassName } from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

type InputProps = Omit<BaseInput.Props, 'size'>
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
function Input({ className, ...props }: InputProps) {
  return (
    <BaseInput
      className={(state) =>
        cn(
          textControlClassName,
          'rounded-lg px-3 py-1.75 system-sm-regular',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

export { Input }
export type { InputChangeEventDetails, InputChangeEventReason, InputProps }
