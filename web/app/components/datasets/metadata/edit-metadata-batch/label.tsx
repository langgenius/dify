'use client'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'

type Props = {
  id?: string
  isDeleted?: boolean
  className?: string
  text: string
}

const Label = ({ id, isDeleted, className, text }: Props) => {
  return (
    <div
      id={id}
      className={cn(
        'w-34 shrink-0 truncate system-xs-medium text-text-tertiary',
        isDeleted && 'text-text-quaternary line-through',
        className,
      )}
    >
      {text}
    </div>
  )
}
export default memo(Label)
