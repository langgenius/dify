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
  { node: 'Start', duration: '0.01 s' },
  { node: 'Knowledge retrieval', duration: '0.42 s' },
  { node: 'LLM', duration: '1.87 s' },
]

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
        className="overflow-hidden rounded-xl border border-divider-subtle bg-components-panel-bg"
      >
        <div className="flex items-center justify-between gap-2 border-b border-divider-subtle px-4 py-2.5">
          <span className="system-xs-semibold text-text-secondary">Last run</span>
          <span className="system-xs-regular text-text-tertiary tabular-nums">2.30 s total</span>
        </div>
        <ol className="flex flex-col divide-y divide-divider-subtle px-4">
          {runLog.map((entry) => (
            <li
              key={entry.node}
              className="flex items-center justify-between gap-3 py-2.5 system-xs-medium text-text-secondary"
            >
              <span className="flex min-w-0 items-center gap-2">
                <StatusDot status="success" className="shrink-0" />
                <span className="truncate">{entry.node}</span>
              </span>
              <span className="shrink-0 system-xs-regular text-text-tertiary tabular-nums">
                {entry.duration}
              </span>
            </li>
          ))}
        </ol>
      </section>
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3">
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
