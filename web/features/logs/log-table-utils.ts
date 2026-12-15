import type { TooltipChangeEventDetails } from '@langgenius/dify-ui/tooltip'

const detailTriggerAttribute = 'data-log-detail-trigger'

export const logDetailTriggerProps = { [detailTriggerAttribute]: true }
export const logDetailTriggerSelector = `button[${detailTriggerAttribute}]`

// Measure on demand so resizing never leaves a stale overflow flag.
export function showOnlyWhenTruncated(open: boolean, details: TooltipChangeEventDetails) {
  const { trigger } = details
  if (open && trigger && trigger.scrollWidth <= trigger.clientWidth) details.cancel()
}
