import type { LabelProps } from '../label'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'
import { useFieldContext } from '../../form-context'
import Label from '../label'

export type Option = {
  label: string
  value: string
}

const getSelectedValue = (value: string | undefined, options: Option[]) => {
  return options.some((option) => option.value === value) ? value : null
}

const getDisplayLabel = (value: string | null, options: Option[], placeholder: string) => {
  return options.find((option) => option.value === value)?.label ?? placeholder
}

type SelectFieldProps = {
  label: string
  labelOptions?: Omit<LabelProps, 'htmlFor' | 'label'>
  options: Option[]
  onChange?: (value: string) => void
  className?: string
  placeholder?: string
  disabled?: boolean
}

const SelectField = ({
  label,
  labelOptions,
  options,
  onChange,
  className,
  placeholder,
  disabled,
}: SelectFieldProps) => {
  const { t } = useTranslation(['common'])
  const field = useFieldContext<string>()
  const placeholderText = placeholder || t(($) => $['placeholder.select'], { ns: 'common' })

  return (
    <div className={cn('flex flex-col gap-y-0.5', className)}>
      <Label htmlFor={field.name} label={label} {...(labelOptions ?? {})} />
      <Select
        items={options}
        value={getSelectedValue(field.state.value, options)}
        disabled={disabled}
        onValueChange={(next) => {
          if (next == null) return
          field.handleChange(next)
          onChange?.(next)
        }}
      >
        <SelectTrigger id={field.name}>
          <SelectValue<string> placeholder={placeholderText}>
            {(nextValue) => getDisplayLabel(nextValue, options, placeholderText)}
          </SelectValue>
          <SelectIcon />
        </SelectTrigger>
        <SelectContent className="bg-components-panel-bg-blur">
          {options.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              <SelectItemText>{option.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

export default SelectField
