import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'

export function CheckboxHeroDemo() {
  return (
    <div className="flex w-80 flex-col gap-3">
      <Field name="showCitations">
        <FieldLabel className="flex items-center gap-2">
          <Checkbox defaultChecked />
          Show citations in replies
        </FieldLabel>
        <FieldDescription className="ps-6">
          Link each answer to the chunks it draws on.
        </FieldDescription>
      </Field>
      <Field name="suggestFollowUps">
        <FieldLabel className="flex items-center gap-2">
          <Checkbox />
          Suggest follow-up questions
        </FieldLabel>
        <FieldDescription className="ps-6">
          Offer three next questions after each answer.
        </FieldDescription>
      </Field>
    </div>
  )
}
