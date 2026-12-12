'use client'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'

type Props = {
  depth?: number
  className?: string
}

const TreeIndentLine = ({ depth = 1, className }: Props) => {
  const depthArray = Array.from({ length: depth }, (_, index) => index)
  return (
    <div className={cn('flex', className)}>
      {depthArray.map((d) => (
        <div key={d} className={cn('mx-2.5 w-px bg-divider-regular')}></div>
      ))}
    </div>
  )
}
export default memo(TreeIndentLine)
