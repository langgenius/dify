import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupSuffixDemo() {
  return (
    <Field name="documentFileName" className="w-full max-w-80">
      <FieldLabel>Document file name</FieldLabel>
      <InputGroup>
        <InputGroupInput
          defaultValue="refund-policy"
          placeholder="product-faq"
          autoCapitalize="none"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
        />
        <InputGroupAddon align="inline-end">.md</InputGroupAddon>
      </InputGroup>
      <FieldDescription>Saved as a Markdown file in the knowledge base.</FieldDescription>
    </Field>
  )
}
