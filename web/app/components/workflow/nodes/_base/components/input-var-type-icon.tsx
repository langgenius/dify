'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { InputVarType } from '../../../types'

type Props = Readonly<{
  className?: string
  type: InputVarType
}>

const INPUT_VAR_TYPE_ICON_VARIANTS = {
  [InputVarType.textInput]: 'i-ri-text-snippet',
  [InputVarType.paragraph]: 'i-ri-align-left',
  [InputVarType.select]: 'i-ri-checkbox-multiple-line',
  [InputVarType.number]: 'i-ri-hashtag',
  [InputVarType.checkbox]: 'i-ri-checkbox-line',
  [InputVarType.jsonObject]: 'i-ri-braces-line',
  [InputVarType.singleFile]: 'i-ri-file-list-2-line',
  [InputVarType.multiFiles]: 'i-ri-file-copy-2-line',
} satisfies Partial<Record<InputVarType, `i-ri-${string}`>>

type SupportedInputVarType = keyof typeof INPUT_VAR_TYPE_ICON_VARIANTS

const inputVarTypeIconVariants = cva('', {
  variants: {
    type: INPUT_VAR_TYPE_ICON_VARIANTS,
  },
  defaultVariants: {
    type: InputVarType.textInput,
  },
})

const isSupportedInputVarType = (type: InputVarType): type is SupportedInputVarType =>
  type in INPUT_VAR_TYPE_ICON_VARIANTS

const InputVarTypeIcon: FC<Props> = ({ className, type }) => {
  const resolvedType = isSupportedInputVarType(type) ? type : InputVarType.textInput
  return (
    <span
      aria-hidden="true"
      className={cn(inputVarTypeIconVariants({ type: resolvedType }), className)}
    />
  )
}
export default React.memo(InputVarTypeIcon)
