import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'

const languages = [
  { label: 'English', value: 'en-US' },
  { label: '简体中文', value: 'zh-Hans' },
  { label: '日本語', value: 'ja-JP' },
  { label: 'Español', value: 'es-ES' },
  { label: 'Français', value: 'fr-FR' },
  { label: 'Deutsch', value: 'de-DE' },
]

export function SelectHeroDemo() {
  return (
    <Select items={languages} defaultValue="en-US">
      <div className="flex w-64 flex-col gap-1">
        <SelectLabel>Response language</SelectLabel>
        <SelectTrigger>
          <SelectValue />
        </SelectTrigger>
      </div>
      <SelectContent>
        {languages.map((language) => (
          <SelectItem key={language.value} value={language.value}>
            <SelectItemText lang={language.value}>{language.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
