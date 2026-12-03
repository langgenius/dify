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
import * as React from 'react'

const runLog = [
  { node: 'Start', duration: '0.01s' },
  { node: 'Knowledge retrieval', duration: '0.42s' },
  { node: 'LLM', duration: '1.87s' },
]

export function CoachmarkHighlightSelectorsDemo() {
  const [open, setOpen] = React.useState(false)
  const actionRef = React.useRef<HTMLButtonElement>(null)

  return (
    <div className="flex w-full max-w-lg flex-col gap-3">
      <div className="flex items-center justify-between">
        <p className="system-md-semibold text-text-primary">Workflow</p>
        <Button onClick={() => setOpen(true)}>Show run tips</Button>
      </div>
      <ol
        data-tour="run-log"
        className="flex flex-col gap-1 rounded-xl border border-divider-subtle bg-components-panel-bg p-4"
      >
        {runLog.map((entry) => (
          <li
            key={entry.node}
            className="flex justify-between system-xs-regular text-text-secondary"
          >
            <span>{entry.node}</span>
            <span className="text-text-tertiary">{entry.duration}</span>
          </li>
        ))}
      </ol>
      <div className="flex items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
        <p className="system-xs-regular text-text-tertiary">Last edited 2 minutes ago</p>
        <Button data-tour="test-run" variant="primary">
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
