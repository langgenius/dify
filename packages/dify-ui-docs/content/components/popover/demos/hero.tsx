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
    <Popover>
      <PopoverTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        Invite members
      </PopoverTrigger>
      <PopoverContent className="flex w-80 flex-col gap-3 p-4">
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
          <Input type="email" placeholder="teammate@example.com" />
        </Field>
        <div className="flex justify-end gap-2">
          <PopoverClose render={<Button size="small" />}>Cancel</PopoverClose>
          <PopoverClose render={<Button size="small" variant="primary" />}>
            Send invite
          </PopoverClose>
        </div>
      </PopoverContent>
    </Popover>
  )
}
