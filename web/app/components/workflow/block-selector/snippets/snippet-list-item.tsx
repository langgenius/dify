import type { ComponentPropsWithoutRef, Ref } from 'react'
import type { SnippetListItem as SnippetListItemData } from '@/types/snippet'
import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'

type SnippetListItemProps = {
  ref?: Ref<HTMLButtonElement>
  snippet: SnippetListItemData
} & ComponentPropsWithoutRef<'button'>

const SnippetListItem = ({ snippet, className, ref, ...props }: SnippetListItemProps) => (
  <button
    type="button"
    ref={ref}
    className={cn(
      'flex w-full flex-col gap-1 rounded-xl border-0 bg-transparent px-3 py-2 text-start outline-hidden hover:bg-background-default-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid data-popup-open:bg-background-default-hover',
      className,
    )}
    {...props}
  >
    <div className="w-full truncate system-md-semibold text-text-secondary">{snippet.name}</div>
    {!!snippet.description && (
      <div className="line-clamp-1 w-full system-sm-regular text-text-tertiary">
        {snippet.description}
      </div>
    )}
  </button>
)

export const SnippetListItemSkeleton = () => (
  <div className="flex w-full flex-col gap-1 px-3 py-2">
    <SkeletonText className="w-40 system-md-semibold" />
    <SkeletonText className="w-60 system-sm-regular" />
  </div>
)

export default SnippetListItem
