import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import {
  Popover,
  PopoverClose,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'

export function PopoverHeroDemo() {
  return (
    <div className="flex w-full max-w-96 flex-wrap items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3">
      <div className="min-w-0">
        <p className="system-sm-semibold text-text-primary">Members</p>
        <p className="system-xs-regular text-text-tertiary tabular-nums">3 of 10 seats used</p>
      </div>
      <Popover>
        <PopoverTrigger
          render={
            <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
          }
        >
          Invite members
        </PopoverTrigger>
        <PopoverContent
          align="end"
          className="flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-3.5 p-4"
        >
          <div className="flex flex-col gap-1">
            <PopoverTitle className="system-md-semibold text-text-primary">
              Invite members
            </PopoverTitle>
            <PopoverDescription className="system-xs-regular text-text-tertiary">
              Invitees join this workspace as editors once they accept the email.
            </PopoverDescription>
          </div>
          <Field name="email">
            <FieldLabel>Email</FieldLabel>
            <Input
              type="email"
              autoComplete="off"
              spellCheck={false}
              placeholder="teammate@example.com"
            />
          </Field>
          <div className="flex justify-end gap-2 pt-0.5">
            <PopoverClose render={<Button size="small" />}>Cancel</PopoverClose>
            <PopoverClose render={<Button size="small" variant="primary" />}>
              Send invite
            </PopoverClose>
          </div>
        </PopoverContent>
      </Popover>
    </div>
  )
}
