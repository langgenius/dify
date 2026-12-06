import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'

export function InputGroupHeroDemo() {
  return (
    <Field name="repositoryUrl" className="w-full max-w-80">
      <FieldLabel>Repository URL</FieldLabel>
      <InputGroup>
        <InputGroupInput
          placeholder="github.com/langgenius/dify"
          inputMode="url"
          autoCapitalize="none"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
        />
        <InputGroupAddon className="pe-0">https://</InputGroupAddon>
      </InputGroup>
      <FieldDescription>The https:// prefix is not part of the value.</FieldDescription>
    </Field>
  )
}
