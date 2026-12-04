import { Button } from '@langgenius/dify-ui/button'
import {
  Coachmark,
  CoachmarkActions,
  CoachmarkArrow,
  CoachmarkClose,
  CoachmarkDescription,
  CoachmarkPopup,
  CoachmarkPortal,
  CoachmarkPositioner,
  CoachmarkSpotlight,
  CoachmarkTitle,
} from '@langgenius/dify-ui/coachmark'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import * as React from 'react'

const runLog = [
  { node: 'Start', status: 'success', statusLabel: 'Succeeded', duration: '0.01 s' },
  { node: 'Knowledge retrieval', status: 'success', statusLabel: 'Succeeded', duration: '0.42 s' },
  { node: 'LLM', status: 'success', statusLabel: 'Succeeded', duration: '1.87 s' },
] as const

export function CoachmarkHighlightSelectorsDemo() {
  const [open, setOpen] = React.useState(false)
  const actionRef = React.useRef<HTMLButtonElement>(null)

  return (
    <div className="flex w-full max-w-lg flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="system-md-semibold text-text-primary">Workflow</p>
        <Button onClick={() => setOpen(true)}>Show run tips</Button>
      </div>
      <section
        data-tour="run-log"
        className="overflow-hidden rounded-xl border border-divider-subtle bg-background-section"
      >
        <div className="flex items-center justify-between gap-2 border-b border-divider-subtle px-4 py-2.5">
          <span className="system-xs-semibold text-text-secondary">Last run</span>
          <span className="system-xs-regular text-text-tertiary tabular-nums">2.30 s total</span>
        </div>
        <ol className="flex flex-col divide-y divide-divider-subtle px-4">
          {runLog.map((entry) => (
            <li key={entry.node} className="flex items-center justify-between gap-3 py-2.5">
              <span className="min-w-0 truncate system-xs-medium text-text-primary">
                {entry.node}
              </span>
              <span className="flex shrink-0 items-center gap-3 system-xs-regular text-text-tertiary tabular-nums">
                <span className="inline-flex items-center gap-1.5 text-text-secondary">
                  <StatusDot status={entry.status} size="small" />
                  {entry.statusLabel}
                </span>
                <span className="w-11 text-end">{entry.duration}</span>
              </span>
            </li>
          ))}
        </ol>
      </section>
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <p className="system-xs-regular text-text-tertiary">Last edited 2 minutes ago</p>
        <Button data-tour="test-run" variant="primary">
          <span aria-hidden="true" className="i-ri-play-line size-4" />
          Test run
        </Button>
      </div>
      <Coachmark
        open={open}
        onOpenChange={() => setOpen(false)}
        target='[data-tour="test-run"]'
        highlightSelectors={['[data-tour="run-log"]']}
      >
        <CoachmarkPortal>
          <CoachmarkSpotlight />
          <CoachmarkPositioner side="bottom">
            <CoachmarkPopup initialFocus={actionRef}>
              <CoachmarkArrow />
              <CoachmarkTitle>Test before you publish</CoachmarkTitle>
              <CoachmarkDescription>
                Each test run lists its nodes above with how long every step took.
              </CoachmarkDescription>
              <CoachmarkActions>
                <CoachmarkClose ref={actionRef}>Got it</CoachmarkClose>
              </CoachmarkActions>
            </CoachmarkPopup>
          </CoachmarkPositioner>
        </CoachmarkPortal>
      </Coachmark>
    </div>
  )
}
