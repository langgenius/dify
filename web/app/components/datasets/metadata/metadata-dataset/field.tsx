'use client'
import type { FC, ReactNode } from 'react'
import { memo } from 'react'

type Props = Readonly<{
  className?: string
  label: string
  children: ReactNode
}>

const Field: FC<Props> = ({ className, label, children }) => {
  return (
    <div className={className}>
      <div className="py-1 system-sm-semibold text-text-secondary">{label}</div>
      <div className="mt-1">{children}</div>
    </div>
  )
}
export default memo(Field)
