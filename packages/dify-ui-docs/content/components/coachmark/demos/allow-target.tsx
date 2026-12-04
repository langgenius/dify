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
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Switch } from '@langgenius/dify-ui/switch'
import * as React from 'react'

export function CoachmarkAllowTargetDemo() {
  const [open, setOpen] = React.useState(false)
  const [published, setPublished] = React.useState(false)
  const [target, setTarget] = React.useState<HTMLElement | null>(null)
  const switchRef = React.useRef<HTMLSpanElement>(null)
  const completedRef = React.useRef(false)

  return (
    <div className="flex w-full max-w-lg flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <p className="truncate system-md-semibold text-text-primary">Customer support bot</p>
          <span className="inline-flex shrink-0 items-center gap-1.5 system-xs-medium text-text-secondary">
            <StatusDot status={published ? 'success' : 'disabled'} size="small" />
            {published ? 'Published' : 'Draft'}
          </span>
        </div>
        <Button
          disabled={published}
          focusableWhenDisabled
          onClick={() => {
            completedRef.current = false
            setOpen(true)
          }}
        >
          Show me how
        </Button>
      </div>
      <section className="rounded-xl border border-divider-subtle bg-background-section px-4 py-3.5">
        <Field name="publicWebApp" className="gap-0.5">
          <FieldLabel className="flex w-full items-center justify-between gap-4">
            Public web app
            <span ref={setTarget} className="inline-flex">
              <Switch
                ref={switchRef}
                checked={published}
                onCheckedChange={(checked) => {
                  setPublished(checked)
                  if (checked) {
                    completedRef.current = true
                    setOpen(false)
                  }
                }}
              />
            </span>
          </FieldLabel>
          <FieldDescription>
            {published ? 'Anyone with the link can chat.' : 'Only workspace members can chat.'}
          </FieldDescription>
        </Field>
      </section>
      <Coachmark
        open={open}
        onOpenChange={() => {
          completedRef.current = false
          setOpen(false)
        }}
        target={target}
        modal="allow-target"
      >
        <CoachmarkPortal>
          <CoachmarkSpotlight />
          <CoachmarkPositioner side="bottom">
            <CoachmarkPopup finalFocus={() => (completedRef.current ? switchRef.current : true)}>
              <CoachmarkArrow />
              <CoachmarkTitle>Publish your web app</CoachmarkTitle>
              <CoachmarkDescription>
                Turn on the switch to share the app with anyone who has the link.
              </CoachmarkDescription>
              <CoachmarkActions>
                <CoachmarkClose>Not now</CoachmarkClose>
              </CoachmarkActions>
            </CoachmarkPopup>
          </CoachmarkPositioner>
        </CoachmarkPortal>
      </Coachmark>
    </div>
  )
}
