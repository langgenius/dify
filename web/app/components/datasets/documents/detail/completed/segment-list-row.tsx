import type { ReactNode } from 'react'
import { Separator } from '@langgenius/dify-ui/separator'

type SegmentListRowProps = {
  checkbox: ReactNode
  children: ReactNode
  isLast: boolean
}

export function SegmentListRow({ checkbox, children, isLast }: SegmentListRowProps) {
  return (
    <div className="flex items-start gap-x-2">
      {checkbox}
      <div className="min-w-0 grow">
        {children}
        {!isLast && <SegmentSeparator />}
      </div>
    </div>
  )
}

export function SegmentSeparator() {
  return (
    <div className="w-full px-3">
      <Separator decorative orientation="horizontal" className="my-1 h-[0.5px] bg-divider-subtle" />
    </div>
  )
}
