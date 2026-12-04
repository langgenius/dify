import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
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
  { value: 'maya', label: 'Maya Chen', role: 'Workspace owner' },
  { value: 'liam', label: 'Liam Brooks', role: 'Prompt engineer' },
  { value: 'nora', label: 'Nora Park', role: 'Data steward' },
  { value: 'owen', label: 'Owen Reed', role: 'Security reviewer' },
  { value: 'yuki', label: 'Yuki Tanaka', role: 'ML engineer' },
  { value: 'elena', label: 'Elena Rossi', role: 'Solutions architect' },
  { value: 'marcus', label: 'Marcus Cole', role: 'Support lead' },
  { value: 'priya', label: 'Priya Nair', role: 'Product manager' },
  { value: 'daniel', label: 'Daniel Kim', role: 'Platform engineer' },
  { value: 'sofia', label: 'Sofia Alvarez', role: 'QA lead' },
  { value: 'lucas', label: 'Lucas Weber', role: 'Docs maintainer' },
  { value: 'hannah', label: 'Hannah Lin', role: 'Compliance officer' },
  { value: 'noah', label: 'Noah Patel', role: 'SRE on-call' },
  { value: 'chloe', label: 'Chloe Laurent', role: 'Frontend engineer' },
  { value: 'mateo', label: 'Mateo Silva', role: 'Backend engineer' },
  { value: 'amara', label: 'Amara Okafor', role: 'Analytics lead' },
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
        <ComboboxInputGroup className="items-start py-1">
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
                      <span className="max-w-32 truncate">{member.label}</span>
                      <ComboboxChipRemove aria-label={`Remove ${member.label}`} />
                    </ComboboxChip>
                  ))}
                  <ComboboxInput
                    placeholder={selectedMembers.length > 0 ? 'Add reviewer…' : 'Search reviewers…'}
                    className="min-w-24 py-0.5"
                  />
                </ComboboxChips>
              )
            }}
          </ComboboxValue>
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
        Reviewers approve changes before the app is published.
        {reviewers.length > 0 && (
          <span className="sr-only">
            {` ${reviewers.length} selected. From the start of the input, press ${direction === 'rtl' ? 'Right' : 'Left'} Arrow to focus the selected reviewers.`}
          </span>
        )}
      </FieldDescription>
    </Field>
  )
}
