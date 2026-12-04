import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'

const sizes = ['xs', 'sm', 'md', 'lg'] as const

export function SwitchSizesDemo() {
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
      {sizes.map((size) => (
        <Field key={size} name={`switch-${size}`}>
          <FieldLabel className="flex items-center gap-2">
            <Switch size={size} defaultChecked />
            {size}
          </FieldLabel>
        </Field>
      ))}
    </div>
  )
}
