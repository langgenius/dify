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
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-divider-subtle px-4 py-3">
        <h3 id={titleId} className="system-md-semibold whitespace-nowrap text-text-primary">
          Run history
        </h3>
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
      <ul aria-labelledby={titleId} className="flex flex-col p-1.5">
        {visibleRuns.map((run) => (
          <li key={run.id} className="flex items-start gap-2.5 rounded-lg px-2.5 py-2">
            <StatusDot
              status={run.status === 'succeeded' ? 'success' : 'error'}
              className="mt-1.5"
            />
            <div className="flex min-w-0 flex-col">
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
