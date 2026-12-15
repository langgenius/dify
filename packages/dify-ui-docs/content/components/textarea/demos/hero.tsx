import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Textarea } from '@langgenius/dify-ui/textarea'

export function TextareaHeroDemo() {
  return (
    <Field name="knowledgeDescription" className="w-full max-w-80">
      <FieldLabel>Description</FieldLabel>
      <Textarea placeholder="e.g. Product FAQs and troubleshooting guides for the support team." />
      <FieldDescription>Helps the agent decide when to search it.</FieldDescription>
    </Field>
  )
}
