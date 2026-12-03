import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'

const reservedNames = ['sys', 'env', 'conversation']

export function FieldCustomValidationDemo() {
  return (
    <div className="w-full max-w-96 rounded-xl border border-divider-subtle bg-components-panel-bg p-5">
      <Field
        name="variable"
        validationMode="onChange"
        validate={(value) => {
          const name = typeof value === 'string' ? value : ''
          if (!name) return 'Enter a variable name.'
          if (!/^[a-z_][a-z0-9_]*$/.test(name))
            return 'Use lowercase letters, digits and underscores, starting with a letter.'
          if (reservedNames.includes(name)) return `${name} is reserved by Dify.`
          return null
        }}
      >
        <FieldLabel>Variable name</FieldLabel>
        <Input
          defaultValue="user_query"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <FieldDescription>Referenced in prompts as {'{{variable_name}}'}.</FieldDescription>
        <FieldError />
      </Field>
    </div>
  )
}
