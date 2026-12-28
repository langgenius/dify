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

const fileTypes = [
  { label: 'PDF', value: 'pdf' },
  { label: 'Markdown', value: 'markdown' },
  { label: 'Word (DOCX)', value: 'docx' },
  { label: 'CSV', value: 'csv' },
  { label: 'Plain text', value: 'txt' },
  { label: 'Images', value: 'image' },
  { label: 'Audio', value: 'audio' },
] as const

type FileType = (typeof fileTypes)[number]['value']

const fileTypeLabels = Object.fromEntries(fileTypes.map((item) => [item.value, item.label])) as {
  [Key in FileType]: string
}

function renderSelected(value: readonly FileType[] | null) {
  if (!value || value.length === 0) return 'Select file types'
  const first = fileTypeLabels[value[0]!]
  return value.length === 1 ? first : `${first} (+${value.length - 1} more)`
}

export function SelectMultipleDemo() {
  return (
    <Field className="w-full max-w-64">
      <Select<FileType, true> multiple items={fileTypes} defaultValue={['pdf', 'markdown']}>
        <SelectLabel>Allowed file types</SelectLabel>
        <SelectTrigger>
          <SelectValue<FileType, true>>{renderSelected}</SelectValue>
          <SelectIcon />
        </SelectTrigger>
        <SelectContent>
          {fileTypes.map((fileType) => (
            <SelectItem<FileType> key={fileType.value} value={fileType.value}>
              <SelectItemText>{fileType.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  )
}
