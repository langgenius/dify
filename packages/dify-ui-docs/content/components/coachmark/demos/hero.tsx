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
  CoachmarkStepLabel,
  CoachmarkTitle,
} from '@langgenius/dify-ui/coachmark'
import {
  Meter,
  MeterIndicator,
  MeterLabel,
  MeterTrack,
  MeterValue,
} from '@langgenius/dify-ui/meter'
import * as React from 'react'

type StepId = 'keys' | 'invite' | 'usage'

type TourStep = {
  id: StepId
  title: string
  description: string
  side: 'bottom' | 'top'
}

const steps: TourStep[] = [
  {
    id: 'keys',
    title: 'Manage API keys',
    description: 'Create a key for each environment and revoke the ones you no longer use.',
    side: 'bottom',
  },
  {
    id: 'invite',
    title: 'Invite your team',
    description: 'Members you invite can build and publish apps in this workspace.',
    side: 'bottom',
  },
  {
    id: 'usage',
    title: 'Watch your usage',
    description: 'Message credits reset on the first day of every month.',
    side: 'top',
  },
]

export function CoachmarkHeroDemo() {
  const [index, setIndex] = React.useState<number | null>(null)
  const [targets, setTargets] = React.useState<Partial<Record<StepId, HTMLElement | null>>>({})
  const [targetRefs] = React.useState(() => ({
    keys: (element: HTMLElement | null) => setTargets((current) => ({ ...current, keys: element })),
    invite: (element: HTMLElement | null) =>
      setTargets((current) => ({ ...current, invite: element })),
    usage: (element: HTMLElement | null) =>
      setTargets((current) => ({ ...current, usage: element })),
  }))
  const actionRef = React.useRef<HTMLButtonElement>(null)
  const step = index === null ? undefined : steps[index]

  return (
    <div className="flex w-full max-w-lg flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="system-md-semibold text-text-primary">Workspace settings</p>
        <Button onClick={() => setIndex(0)}>Start tour</Button>
      </div>
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-background-section p-4">
        <div className="min-w-0">
          <p className="system-sm-semibold text-text-primary">Members</p>
          <p className="system-xs-regular text-text-tertiary tabular-nums">3 of 10 seats used</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button ref={targetRefs.keys}>API keys</Button>
          <Button ref={targetRefs.invite} variant="primary">
            Invite members
          </Button>
        </div>
      </section>
      <section
        ref={targetRefs.usage}
        className="flex flex-col gap-2.5 rounded-xl border border-divider-subtle bg-background-section p-4"
      >
        <div className="flex items-center justify-between gap-2">
          <p className="system-sm-semibold text-text-primary">Usage this month</p>
          <span className="system-xs-regular text-text-tertiary">Resets May 1</span>
        </div>
        <Meter
          value={1240}
          max={5000}
          format={{ maximumFractionDigits: 0 }}
          getAriaValueText={(formattedValue) => `${formattedValue} of 5,000 message credits`}
          className="flex flex-col gap-1.5"
        >
          <div className="flex items-center justify-between gap-2">
            <MeterLabel>Message credits</MeterLabel>
            <MeterValue className="tabular-nums">
              {(formattedValue) => `${formattedValue} / 5,000`}
            </MeterValue>
          </div>
          <MeterTrack>
            <MeterIndicator />
          </MeterTrack>
        </Meter>
      </section>
      <Coachmark
        open={step !== undefined}
        onOpenChange={() => setIndex(null)}
        target={step ? (targets[step.id] ?? null) : null}
        payload={step && index !== null ? { index, step } : undefined}
      >
        {({ payload: { index: shownIndex, step: shown } }) => (
          <CoachmarkPortal>
            <CoachmarkSpotlight />
            <CoachmarkPositioner side={shown.side}>
              <CoachmarkPopup initialFocus={actionRef}>
                <CoachmarkArrow />
                <CoachmarkTitle>
                  <CoachmarkStepLabel>
                    Step {shownIndex + 1} of {steps.length}
                  </CoachmarkStepLabel>
                  {shown.title}
                </CoachmarkTitle>
                <CoachmarkDescription>{shown.description}</CoachmarkDescription>
                <CoachmarkActions>
                  <CoachmarkClose>Skip tour</CoachmarkClose>
                  <Button
                    ref={actionRef}
                    variant="primary"
                    className="min-w-20"
                    onClick={() => setIndex(shownIndex + 1 < steps.length ? shownIndex + 1 : null)}
                  >
                    {shownIndex + 1 < steps.length ? 'Next' : 'Done'}
                  </Button>
                </CoachmarkActions>
              </CoachmarkPopup>
            </CoachmarkPositioner>
          </CoachmarkPortal>
        )}
      </Coachmark>
    </div>
  )
}
