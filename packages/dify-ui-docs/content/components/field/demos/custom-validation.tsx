import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

const reservedNames = ['sys', 'env', 'conversation']

export function FieldCustomValidationDemo() {
  return (
    <Field
      name="variable"
      validationMode="onChange"
      className="w-full max-w-96"
      validate={(value) => {
        const name = typeof value === 'string' ? value : ''
        if (!name) return 'Enter a variable name.'
        if (!/^[a-z][a-z0-9_]*$/.test(name))
          return 'Use lowercase letters, digits and underscores, starting with a letter.'
        if (reservedNames.includes(name)) return `${name} is reserved by Dify.`
        return null
      }}
    >
      <FieldLabel>Variable name</FieldLabel>
      <Input
        defaultValue="user_query"
        placeholder="document_text"
        autoComplete="off"
        autoCapitalize="none"
        autoCorrect="off"
        spellCheck={false}
      />
      <FieldDescription>Referenced in prompts as {'{{variable_name}}'}.</FieldDescription>
      <FieldError />
    </Field>
  )
}
