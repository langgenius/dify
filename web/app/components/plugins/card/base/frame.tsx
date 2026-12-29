import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

export default function CardFrame({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      {...props}
      className={cn(
        'relative overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs',
        className,
      )}
    />
  )
}
