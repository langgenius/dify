import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import * as React from 'react'

const pageSizes = [10, 25, 50] as const

type PageSize = (typeof pageSizes)[number]

export function SegmentedControlTypedValueDemo() {
  const [pageSize, setPageSize] = React.useState<PageSize>(25)

  return (
    <div className="flex flex-col items-start gap-2">
      <SegmentedControl<PageSize>
        value={pageSize}
        onValueChange={setPageSize}
        aria-label="Logs per page"
      >
        {pageSizes.map((size) => (
          <SegmentedControlItem<PageSize> key={size} value={size} className="tabular-nums">
            {size}
          </SegmentedControlItem>
        ))}
      </SegmentedControl>
      <p className="system-xs-regular text-text-tertiary tabular-nums">
        Showing {pageSize} logs per page.
      </p>
    </div>
  )
}
