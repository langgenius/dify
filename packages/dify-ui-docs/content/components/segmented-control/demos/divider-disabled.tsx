import {
  SegmentedControl,
  SegmentedControlDivider,
  SegmentedControlItem,
} from '@langgenius/dify-ui/segmented-control'

export function SegmentedControlDividerDisabledDemo() {
  return (
    <SegmentedControl defaultValue="7d" aria-label="Time range">
      <SegmentedControlItem value="today">Today</SegmentedControlItem>
      <SegmentedControlDivider />
      <SegmentedControlItem value="7d">7 days</SegmentedControlItem>
      <SegmentedControlDivider />
      <SegmentedControlItem value="30d">30 days</SegmentedControlItem>
      <SegmentedControlDivider />
      <SegmentedControlItem value="12m" disabled>
        12 months
      </SegmentedControlItem>
    </SegmentedControl>
  )
}
