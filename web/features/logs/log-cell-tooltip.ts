import type { TooltipChangeEventDetails } from '@langgenius/dify-ui/tooltip'

// Measure on demand so column resizing never leaves a stale overflow flag.
export function showOnlyWhenTruncated(open: boolean, details: TooltipChangeEventDetails) {
  const { trigger } = details
  if (open && trigger && trigger.scrollWidth <= trigger.clientWidth) details.cancel()
}
