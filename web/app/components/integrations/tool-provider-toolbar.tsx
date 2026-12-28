import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { SearchInput } from '@/app/components/base/search-input'

type ToolProviderToolbarProps = {
  /** The action at the end of the toolbar. */
  children?: ReactNode
  className?: string
  keywords: string
  onKeywordsChange: (keywords: string) => void
}

export function ToolProviderToolbar({
  children,
  className,
  keywords,
  onKeywordsChange,
}: ToolProviderToolbarProps) {
  return (
    <div
      className={cn('flex w-full min-w-50 shrink-0 items-center justify-between gap-2', className)}
    >
      <div className="flex min-w-0 items-center">
        <SearchInput className="w-50" value={keywords} onValueChange={onKeywordsChange} />
      </div>
      {children}
    </div>
  )
}
