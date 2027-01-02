import type { ReactNode } from 'react'
import type { BoxGroupProps } from './box-group'
import type { FieldProps } from './field'
import { BoxGroup } from './box-group'
import { Field } from './field'

type BoxGroupFieldProps = {
  children?: ReactNode
  boxGroupProps?: Omit<BoxGroupProps, 'children'>
  fieldProps?: Omit<FieldProps, 'children'>
}
export const BoxGroupField = ({ children, fieldProps, boxGroupProps }: BoxGroupFieldProps) => {
  return (
    <BoxGroup {...boxGroupProps}>
      <Field {...fieldProps}>{children}</Field>
    </BoxGroup>
  )
}
