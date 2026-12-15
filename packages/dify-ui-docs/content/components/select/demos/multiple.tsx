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
    <Select<FileType, true> multiple items={fileTypes} defaultValue={['pdf', 'markdown']}>
      <div className="flex w-full max-w-64 flex-col gap-1">
        <SelectLabel>Allowed file types</SelectLabel>
        <SelectTrigger>
          <SelectValue<FileType, true>>{renderSelected}</SelectValue>
          <SelectIcon />
        </SelectTrigger>
      </div>
      <SelectContent>
        {fileTypes.map((fileType) => (
          <SelectItem<FileType> key={fileType.value} value={fileType.value}>
            <SelectItemText>{fileType.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
