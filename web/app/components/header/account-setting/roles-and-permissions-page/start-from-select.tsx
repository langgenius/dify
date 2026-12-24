import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'

const BLANK = 'blank'

export function StartFromSelect<Option extends { id: string; name: string }>({
  options,
  onSelect,
}: {
  options: Option[]
  /** Receives nothing when starting from scratch. */
  onSelect: (option: Option | undefined) => void
}) {
  const { t } = useTranslation(['permission'])

  return (
    <Field className="w-full sm:w-70">
      <Select<string>
        items={[
          { value: BLANK, label: t(($) => $['startFrom.blank']) },
          ...options.map(({ id, name }) => ({ value: id, label: name })),
        ]}
        defaultValue={BLANK}
        onValueChange={(id) => onSelect(options.find((option) => option.id === id))}
      >
        <SelectLabel>{t(($) => $['startFrom.label'])}</SelectLabel>
        <SelectTrigger>
          <SelectValue />
          <SelectIcon />
        </SelectTrigger>
        <SelectContent>
          <SelectItem<string> value={BLANK}>
            <SelectItemText>{t(($) => $['startFrom.blank'])}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
          {options.map(({ id, name }) => (
            <SelectItem<string> key={id} value={id}>
              <SelectItemText>{name}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  )
}
