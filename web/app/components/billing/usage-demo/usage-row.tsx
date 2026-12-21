import type { ReactNode } from 'react'
import type { Resource } from './fixtures'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'

export function ResourceName({ resource, subtitle }: { resource: Resource; subtitle?: ReactNode }) {
  const { i18n } = useTranslation([])
  return (
    <span className="flex min-w-0 items-center gap-2.5">
      <span
        className={cn(
          'inline-flex size-7 shrink-0 items-center justify-center rounded-lg ring-1 ring-effects-icon-border ring-inset',
          resource.color,
        )}
      >
        <span aria-hidden className={cn('size-4', resource.icon)} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block system-sm-medium wrap-anywhere text-text-primary">
          {i18n.language.startsWith('zh') ? resource.zh : resource.name}
        </span>
        {subtitle}
      </span>
    </span>
  )
}

export function UsageShare({
  count,
  total,
  color = 'bg-util-colors-blue-blue-500',
}: {
  count: number
  total: number
  color?: string
}) {
  const percentage = total ? (count / total) * 100 : 0
  return (
    <span className="flex items-center justify-end gap-2">
      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-background-section-burn">
        <span
          className={cn(
            'block h-full rounded-full transition-[width] duration-300',
            count > 0 && 'min-w-1.5',
            color,
          )}
          style={{ width: `${percentage}%` }}
        />
      </span>
      <span className="w-11 text-end system-xs-medium text-text-secondary">
        {percentage.toFixed(1)}%
      </span>
    </span>
  )
}
