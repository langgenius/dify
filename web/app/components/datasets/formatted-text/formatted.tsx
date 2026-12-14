import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

type FormattedTextProps = ComponentProps<'p'>

export const FormattedText = (props: FormattedTextProps) => {
  const { className, ...rest } = props
  return (
    <p {...rest} className={cn('leading-7', className)}>
      {props.children}
    </p>
  )
}
