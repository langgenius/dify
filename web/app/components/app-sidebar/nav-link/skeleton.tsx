import { cn } from '@langgenius/dify-ui/cn'

/**
 * Stands in for sidebar links until it is known which ones to show, so that no link moves. It
 * continues the bars of the startup outline in `index.html`.
 */
export function NavLinkSkeleton({
  count = 5,
  expand = true,
}: {
  count?: number
  expand?: boolean
}) {
  return Array.from({ length: count }, (_, index) => (
    <div
      key={index}
      aria-hidden
      data-nav-skeleton
      className={cn('flex h-8 items-center', expand ? 'ps-2' : 'w-8 justify-center')}
    >
      <div
        className={cn('h-4 rounded-md bg-text-quaternary opacity-20', expand ? 'w-28' : 'w-6')}
      />
    </div>
  ))
}
