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

  return (
    <div className="flex w-full max-w-lg flex-col gap-3">
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-util-colors-blue-light-blue-light-500 text-text-primary-on-surface">
            <span aria-hidden="true" className="i-ri-chat-smile-2-line size-4" />
          </span>
          <p className="truncate system-md-semibold text-text-primary">Customer support bot</p>
        </div>
        {published ? (
          <span className="flex shrink-0 items-center gap-1.5 system-xs-medium text-text-secondary">
            <StatusDot status="success" />
            Published
          </span>
        ) : (
          <Button onClick={() => setOpen(true)}>Show me how</Button>
        )}
      </div>
      <section className="rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3.5">
        <Field name="publicWebApp" className="gap-0.5">
          <FieldLabel className="flex w-full items-center justify-between gap-4">
            Public web app
            <span ref={setTarget} className="inline-flex">
              <Switch
                checked={published}
                onCheckedChange={(checked) => {
                  setPublished(checked)
                  if (checked) setOpen(false)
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
        onOpenChange={() => setOpen(false)}
        target={target}
        modal="allow-target"
      >
        <CoachmarkPortal>
          <CoachmarkSpotlight />
          <CoachmarkPositioner side="bottom">
            <CoachmarkPopup>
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
