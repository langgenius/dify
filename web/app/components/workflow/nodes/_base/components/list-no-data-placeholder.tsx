'use client'
import type { ReactNode } from 'react'
import { memo } from 'react'

type Props = {
  children: ReactNode
}

const ListNoDataPlaceholder = ({ children }: Props) => {
  return (
    <div className="flex min-h-10.5 w-full items-center justify-center rounded-[10px] bg-background-section system-xs-regular text-text-tertiary">
      {children}
    </div>
  )
}
export default memo(ListNoDataPlaceholder)
