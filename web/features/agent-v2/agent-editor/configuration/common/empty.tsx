'use client'

import { cn } from '@langgenius/dify-ui/cn'

export function ConfigureSectionEmpty({
  className,
  description,
  title,
}: {
  className?: string
  description: string
  title: string
}) {
  return (
    <div
      className={cn(
        'flex w-full flex-col items-start gap-1 rounded-xl bg-background-section p-3 text-text-tertiary',
        className,
      )}
    >
      <p className="w-full system-xs-medium">{title}</p>
      <p className="w-full system-xs-regular">{description}</p>
    </div>
  )
}
