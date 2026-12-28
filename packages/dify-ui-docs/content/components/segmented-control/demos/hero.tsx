import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import * as React from 'react'

type RunFilter = 'all' | 'succeeded' | 'failed'

const runs = [
  { id: 'run-4821', name: 'Summarize support ticket', status: 'succeeded', time: '2 min ago' },
  { id: 'run-4820', name: 'Translate release notes', status: 'failed', time: '9 min ago' },
  { id: 'run-4819', name: 'Classify inbound email', status: 'succeeded', time: '14 min ago' },
  { id: 'run-4818', name: 'Generate weekly report', status: 'failed', time: '1 hr ago' },
] as const

export function SegmentedControlHeroDemo() {
  const [filter, setFilter] = React.useState<RunFilter>('all')
  const titleId = React.useId()
  const visibleRuns = filter === 'all' ? runs : runs.filter((run) => run.status === filter)

  return (
    <div className="flex w-full max-w-sm flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p id={titleId} className="system-sm-semibold whitespace-nowrap text-text-primary">
          Run history
        </p>
        <SegmentedControl<RunFilter>
          value={filter}
          onValueChange={setFilter}
          aria-label="Filter runs by status"
        >
          <SegmentedControlItem<RunFilter> value="all">All</SegmentedControlItem>
          <SegmentedControlItem<RunFilter> value="succeeded">Succeeded</SegmentedControlItem>
          <SegmentedControlItem<RunFilter> value="failed">Failed</SegmentedControlItem>
        </SegmentedControl>
      </div>
      <ul aria-labelledby={titleId} className="flex flex-col divide-y divide-divider-subtle">
        {visibleRuns.map((run) => (
          <li key={run.id} className="flex items-start gap-2.5 py-2.5 first:pt-0 last:pb-0">
            <StatusDot
              status={run.status === 'succeeded' ? 'success' : 'error'}
              className="mt-1.5"
            />
            <div className="flex min-w-0 flex-1 flex-col">
              <span className="truncate system-sm-medium text-text-secondary">{run.name}</span>
              <span className="system-xs-regular text-text-tertiary">
                {run.status === 'succeeded' ? 'Succeeded' : 'Failed'} · {run.time}
              </span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
