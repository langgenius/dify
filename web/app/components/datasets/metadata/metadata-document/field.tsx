'use client'
import type { ReactNode } from 'react'
import { memo } from 'react'

type Props = {
  label: string
  children: ReactNode
}

const Field = ({ label, children }: Props) => {
  return (
    <div className="flex items-start space-x-2">
      <div className="w-32 shrink-0 items-center truncate py-1 system-xs-medium text-text-tertiary">
        {label}
      </div>
      <div className="w-61 shrink-0">{children}</div>
    </div>
  )
}

export default memo(Field)
