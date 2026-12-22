'use client'
import type { ReactNode } from 'react'
import { memo } from 'react'

type Props = {
  className?: string
  label: string
  children: ReactNode
}

const Field = ({ className, label, children }: Props) => {
  return (
    <div className={className}>
      <div className="py-1 system-sm-semibold text-text-secondary">{label}</div>
      <div className="mt-1">{children}</div>
    </div>
  )
}
export default memo(Field)
