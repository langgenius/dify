import type { InputType } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { cva } from 'class-variance-authority'
import * as React from 'react'

const inputTypeIconVariants = cva('size-4 shrink-0 text-text-tertiary', {
  variants: {
    type: {
      'text-input': 'i-ri-text-snippet',
      paragraph: 'i-ri-align-left',
      number: 'i-ri-hashtag',
      select: 'i-ri-list-check-3',
      checkbox: 'i-ri-checkbox-line',
      file: 'i-ri-file-text-line',
      'file-list': 'i-ri-file-copy-2-line',
    } satisfies Record<InputType, `i-ri-${string}`>,
  },
})

type InputTypeIconProps = {
  type: InputType
  className?: string
}

const InputTypeIcon = ({ type, className }: InputTypeIconProps) => (
  <span aria-hidden="true" className={cn(inputTypeIconVariants({ type }), className)} />
)

export default React.memo(InputTypeIcon)
