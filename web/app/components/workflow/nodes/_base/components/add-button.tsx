'use client'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'

type Props = {
  className?: string
  text: string
  onClick: () => void
}

const AddButton = ({ className, text, onClick }: Props) => {
  return (
    <Button className={cn('w-full', className)} variant="tertiary" size="medium" onClick={onClick}>
      <span aria-hidden="true" className="i-ri-add-line size-3.5" />
      <div>{text}</div>
    </Button>
  )
}
export default memo(AddButton)
