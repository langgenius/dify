import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@langgenius/dify-ui/tooltip'

const layouts = [
  { value: 'grid', label: 'Grid view', icon: 'i-ri-layout-grid-line' },
  { value: 'list', label: 'List view', icon: 'i-ri-list-check' },
]

export function SegmentedControlIconsDemo() {
  return (
    <div className="flex flex-wrap items-center justify-center gap-6">
      <SegmentedControl defaultValue="preview" aria-label="Output view">
        <SegmentedControlItem value="preview">
          <span aria-hidden="true" className="i-ri-eye-line size-4 shrink-0" />
          <span className="px-0.5">Preview</span>
        </SegmentedControlItem>
        <SegmentedControlItem value="markdown">
          <span aria-hidden="true" className="i-ri-markdown-line size-4 shrink-0" />
          <span className="px-0.5">Markdown</span>
        </SegmentedControlItem>
      </SegmentedControl>
      <TooltipProvider>
        <SegmentedControl defaultValue="grid" aria-label="App layout">
          {layouts.map((layout) => (
            <Tooltip key={layout.value}>
              <TooltipTrigger
                render={
                  <SegmentedControlItem value={layout.value} aria-label={layout.label}>
                    <span aria-hidden="true" className={`${layout.icon} size-4 shrink-0`} />
                  </SegmentedControlItem>
                }
              />
              <TooltipContent>{layout.label}</TooltipContent>
            </Tooltip>
          ))}
        </SegmentedControl>
      </TooltipProvider>
    </div>
  )
}
