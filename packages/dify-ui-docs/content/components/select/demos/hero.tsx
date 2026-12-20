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

const languages = [
  { label: 'English', value: 'en-US' },
  { label: '简体中文', value: 'zh-Hans' },
  { label: '日本語', value: 'ja-JP' },
  { label: 'Español', value: 'es-ES' },
  { label: 'Français', value: 'fr-FR' },
  { label: 'Deutsch', value: 'de-DE' },
] as const

type LanguageCode = (typeof languages)[number]['value']

export function SelectHeroDemo() {
  return (
    <Field className="w-full max-w-64">
      <Select<LanguageCode> items={languages} defaultValue="en-US">
        <SelectLabel>Response language</SelectLabel>
        <SelectTrigger>
          <SelectValue<LanguageCode>
            render={(props, state) => <span {...props} lang={state.value ?? undefined} />}
          />
          <SelectIcon />
        </SelectTrigger>
        <SelectContent>
          {languages.map((language) => (
            <SelectItem<LanguageCode> key={language.value} value={language.value}>
              <SelectItemText lang={language.value}>{language.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  )
}
