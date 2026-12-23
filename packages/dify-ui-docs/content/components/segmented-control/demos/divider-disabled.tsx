import {
  SegmentedControl,
  SegmentedControlDivider,
  SegmentedControlItem,
} from '@langgenius/dify-ui/segmented-control'
import * as React from 'react'

export function SegmentedControlDividerDisabledDemo() {
  const noteId = React.useId()

  return (
    <div className="flex flex-col items-start gap-2">
      <SegmentedControl defaultValue="7d" aria-label="Time range">
        <SegmentedControlItem value="today">Today</SegmentedControlItem>
        <SegmentedControlDivider />
        <SegmentedControlItem value="7d">7 days</SegmentedControlItem>
        <SegmentedControlDivider />
        <SegmentedControlItem value="30d">30 days</SegmentedControlItem>
        <SegmentedControlDivider />
        <SegmentedControlItem value="12m" disabled aria-describedby={noteId}>
          12 months
        </SegmentedControlItem>
      </SegmentedControl>
      <p id={noteId} className="system-xs-regular text-text-tertiary">
        12-month retention requires the Team plan.
      </p>
    </div>
  )
}
