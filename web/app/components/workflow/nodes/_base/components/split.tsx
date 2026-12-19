'use client'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'

type Props = {
  className?: string
}

const Split = ({ className }: Props) => {
  return <div className={cn(className, 'h-[0.5px] bg-divider-subtle')}></div>
}
export default memo(Split)
