import { SegmentedControl, SegmentedControlDivider, SegmentedControlItem } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

describeVisual('segmented-control', {
  matrix: {
    width: 480,
    render: () => (
      <div className="flex flex-col items-start gap-4">
        <div className="flex flex-col gap-1.5">
          <div className="system-xs-medium text-text-tertiary">
            Active, default, and disabled item
          </div>
          <SegmentedControl defaultValue="active" aria-label="Text segmented control">
            <SegmentedControlItem value="default">
              <span aria-hidden="true" className="i-ri-list-check-2 size-4 shrink-0" />
              <span className="px-0.5">List</span>
            </SegmentedControlItem>
            <SegmentedControlDivider />
            <SegmentedControlItem value="active">
              <span aria-hidden="true" className="i-ri-layout-grid-line size-4 shrink-0" />
              <span className="px-0.5">Grid</span>
            </SegmentedControlItem>
            <SegmentedControlDivider />
            <SegmentedControlItem value="disabled" disabled>
              <span aria-hidden="true" className="i-ri-kanban-view size-4 shrink-0" />
              <span className="px-0.5">Board</span>
            </SegmentedControlItem>
          </SegmentedControl>
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="system-xs-medium text-text-tertiary">Icon-only</div>
          <SegmentedControl defaultValue="desktop" aria-label="Viewport segmented control">
            <SegmentedControlItem value="desktop" aria-label="Desktop view">
              <span aria-hidden="true" className="i-ri-computer-line size-4 shrink-0" />
            </SegmentedControlItem>
            <SegmentedControlDivider />
            <SegmentedControlItem value="tablet" aria-label="Tablet view">
              <span aria-hidden="true" className="i-ri-tablet-line size-4 shrink-0" />
            </SegmentedControlItem>
            <SegmentedControlDivider />
            <SegmentedControlItem value="mobile" disabled aria-label="Mobile view">
              <span aria-hidden="true" className="i-ri-smartphone-line size-4 shrink-0" />
            </SegmentedControlItem>
          </SegmentedControl>
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="system-xs-medium text-text-tertiary">Disabled selection</div>
          <SegmentedControl defaultValue="locked" disabled aria-label="Disabled segmented control">
            <SegmentedControlItem value="locked">Selected disabled</SegmentedControlItem>
            <SegmentedControlDivider />
            <SegmentedControlItem value="other">Unselected disabled</SegmentedControlItem>
          </SegmentedControl>
        </div>
      </div>
    ),
  },
})
