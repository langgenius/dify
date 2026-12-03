import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'

const sizes = [
  { size: 'xs', label: 'Extra small' },
  { size: 'sm', label: 'Small' },
  { size: 'md', label: 'Medium' },
  { size: 'lg', label: 'Large' },
] as const

export function SwitchSizesDemo() {
  return (
    <div className="flex flex-wrap items-center gap-6">
      {sizes.map(({ size, label }) => (
        <Field key={size} name={`switch-${size}`}>
          <FieldLabel className="flex items-center gap-2">
            <Switch size={size} defaultChecked />
            {label}
          </FieldLabel>
        </Field>
      ))}
    </div>
  )
}
