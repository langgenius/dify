'use client'

import type * as React from 'react'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { Field as BaseField } from '@base-ui/react/field'
import { cva } from 'class-variance-authority'
import { cn } from '../cn'
import { textControlClassName, textControlRadiusBySize } from '../internal/form-control'
import { resolveClassName } from '../internal/resolve-class-name'

const textareaVariants = cva([textControlClassName, 'min-h-20 overflow-auto'], {
  variants: {
    /**
     * The padding, corner radius, and type scale of the textarea.
     * @default 'md'
     */
    size: {
      sm: [textControlRadiusBySize.sm, 'px-2 py-1 system-xs-regular'],
      md: [textControlRadiusBySize.md, 'px-3 py-2 system-sm-regular'],
      lg: [textControlRadiusBySize.lg, 'px-4 py-2 system-md-regular'],
    },
  },
  defaultVariants: {
    size: 'md',
  },
})

type TextareaValue = string | number
type TextareaChangeEventDetails = BaseField.Control.ChangeEventDetails
type TextareaOnValueChange = (value: string, eventDetails: TextareaChangeEventDetails) => void

type ControlledTextareaProps = {
  /**
   * The controlled value of the textarea. Requires `onValueChange`.
   *
   * To render an uncontrolled textarea, use the `defaultValue` prop instead.
   */
  value: TextareaValue
  defaultValue?: never
  /**
   * Callback fired when the value changes.
   */
  onValueChange: TextareaOnValueChange
}

type UncontrolledTextareaProps = {
  value?: never
  /**
   * The uncontrolled value of the textarea when it is initially rendered.
   *
   * To render a controlled textarea, use the `value` prop instead.
   */
  defaultValue?: TextareaValue
  onValueChange?: TextareaOnValueChange
}

type TextareaNativeProps = React.ComponentProps<'textarea'>
type TextareaOnlyProps = Pick<TextareaNativeProps, 'cols' | 'rows' | 'wrap'>
type TextareaElementProps = Omit<
  TextareaNativeProps,
  | 'children'
  | 'className'
  | 'cols'
  | 'defaultValue'
  | 'onChange'
  | 'rows'
  | 'size'
  | 'style'
  | 'value'
  | 'wrap'
>

type TextareaControlProps = ControlledTextareaProps | UncontrolledTextareaProps
type TextareaVariantProps = NonNullableVariantProps<typeof textareaVariants>
type FieldControlTextareaProps = Omit<
  BaseField.Control.Props,
  'className' | 'defaultValue' | 'onValueChange' | 'render' | 'value'
>

type TextareaProps = TextareaElementProps &
  Pick<BaseField.Control.Props, 'className' | 'style'> &
  TextareaOnlyProps &
  TextareaControlProps &
  TextareaVariantProps & {
    children?: never
  }

/**
 * A multiline text input that integrates with `Field` for labeling and validation.
 * Renders a `<textarea>` element.
 *
 * Controlled usage requires both `value` and `onValueChange`.
 *
 * Upstream: [Base UI Field](https://base-ui.com/react/components/field)
 */
function Textarea({
  className,
  cols,
  defaultValue,
  onValueChange,
  ref,
  rows,
  size = 'md',
  value,
  wrap,
  ...controlProps
}: TextareaProps) {
  // Base UI types Field.Control as an input even when render replaces it with a textarea.
  const fieldControlProps = controlProps as FieldControlTextareaProps

  return (
    <BaseField.Control
      {...fieldControlProps}
      className={(state) => cn(textareaVariants({ size }), resolveClassName(className, state))}
      defaultValue={defaultValue}
      onValueChange={onValueChange}
      ref={ref}
      render={<textarea cols={cols} rows={rows} wrap={wrap} />}
      value={value}
    />
  )
}

export { Textarea }

export type { TextareaProps }
