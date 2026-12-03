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
import { Switch } from '@langgenius/dify-ui/switch'
import * as React from 'react'

export function CoachmarkAllowTargetDemo() {
  const [open, setOpen] = React.useState(false)
  const [published, setPublished] = React.useState(false)
  const [target, setTarget] = React.useState<HTMLElement | null>(null)
  const labelId = React.useId()

  return (
    <div className="flex w-full max-w-lg flex-col gap-3">
      <div className="flex items-center justify-between">
        <p className="system-md-semibold text-text-primary">Customer support bot</p>
        {!published && <Button onClick={() => setOpen(true)}>Show me how</Button>}
      </div>
      <section className="flex items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
        <div>
          <p id={labelId} className="system-sm-semibold text-text-primary">
            Public web app
          </p>
          <p className="system-xs-regular text-text-tertiary">
            {published ? 'Anyone with the link can chat' : 'Only workspace members can chat'}
          </p>
        </div>
        <Switch
          ref={setTarget}
          aria-labelledby={labelId}
          checked={published}
          onCheckedChange={(checked) => {
            setPublished(checked)
            if (checked) setOpen(false)
          }}
        />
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
