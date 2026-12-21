import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxChipText,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxValue,
} from '@langgenius/dify-ui/combobox'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import * as React from 'react'

type Member = {
  value: string
  label: string
  role: string
}

const members: Member[] = [
  { value: 'maya', label: 'Maya Chen', role: 'Managing editor' },
  { value: 'liam', label: 'Liam Brooks', role: 'Copy editor' },
  { value: 'nora', label: 'Nora Park', role: 'Researcher' },
  { value: 'owen', label: 'Owen Reed', role: 'Fact checker' },
  { value: 'yuki', label: 'Yuki Tanaka', role: 'Illustrator' },
  { value: 'elena', label: 'Elena Rossi', role: 'Photographer' },
  { value: 'marcus', label: 'Marcus Cole', role: 'Social editor' },
  { value: 'priya', label: 'Priya Nair', role: 'Project manager' },
  { value: 'daniel', label: 'Daniel Kim', role: 'Video editor' },
  { value: 'sofia', label: 'Sofia Alvarez', role: 'Proofreader' },
  { value: 'lucas', label: 'Lucas Weber', role: 'Translator' },
  { value: 'hannah', label: 'Hannah Lin', role: 'Legal reviewer' },
  { value: 'noah', label: 'Noah Patel', role: 'Accessibility lead' },
  { value: 'chloe', label: 'Chloe Laurent', role: 'Web producer' },
  { value: 'mateo', label: 'Mateo Silva', role: 'Data journalist' },
  { value: 'amara', label: 'Amara Okafor', role: 'Marketing lead' },
]

export function ComboboxMultipleChipsDemo() {
  const [reviewers, setReviewers] = React.useState<Member[]>([members[0]!, members[1]!])
  const direction = useDirection()

  return (
    <Field name="reviewers" className="w-full max-w-80">
      <FieldLabel>Reviewers</FieldLabel>
      <Combobox<Member, true>
        items={members}
        multiple
        value={reviewers}
        onValueChange={setReviewers}
      >
        <ComboboxInputGroup>
          <ComboboxValue<Member, true>>
            {(selected) => {
              const selectedMembers = selected ?? []

              return (
                <ComboboxChips
                  aria-label={selectedMembers.length > 0 ? 'Selected reviewers' : undefined}
                >
                  {selectedMembers.map((member) => (
                    <ComboboxChip
                      key={member.value}
                      aria-description="Press Backspace or Delete to remove"
                    >
                      <ComboboxChipText>{member.label}</ComboboxChipText>
                      <ComboboxChipRemove aria-label={`Remove ${member.label}`} />
                    </ComboboxChip>
                  ))}
                  <ComboboxInput placeholder="e.g. Nora Park" />
                </ComboboxChips>
              )
            }}
          </ComboboxValue>
          <ComboboxInputTrigger />
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
              <ComboboxEmpty>No member matches.</ComboboxEmpty>
              <ComboboxList<Member>>
                {(member) => (
                  <ComboboxItem key={member.value} value={member}>
                    <ComboboxItemText>
                      {member.label}{' '}
                      <span className="ms-1 system-xs-regular text-text-tertiary">
                        {member.role}
                      </span>
                    </ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                )}
              </ComboboxList>
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
      <FieldDescription>
        Reviewers sign off before the article goes live.
        {reviewers.length > 0 && (
          <span className="sr-only">
            {` ${reviewers.length} selected. From the start of the input, press ${direction === 'rtl' ? 'Right' : 'Left'} Arrow to focus the selected reviewers.`}
          </span>
        )}
      </FieldDescription>
    </Field>
  )
}
