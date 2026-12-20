import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'

const languages = [
  { label: 'Arabic', value: 'ar' },
  { label: 'Chinese', value: 'zh' },
  { label: 'English', value: 'en' },
  { label: 'French', value: 'fr' },
  { label: 'German', value: 'de' },
  { label: 'Hindi', value: 'hi' },
  { label: 'Japanese', value: 'ja' },
  { label: 'Portuguese', value: 'pt' },
  { label: 'Spanish', value: 'es' },
] as const

type Language = (typeof languages)[number]['value']

const languageLabels = Object.fromEntries(
  languages.map((language) => [language.value, language.label]),
) as { [Key in Language]: string }

function renderSelected(value: readonly Language[] | null) {
  if (!value || value.length === 0) return 'Select languages'
  const first = languageLabels[value[0]!]
  return value.length === 1 ? first : `${first} (+${value.length - 1} more)`
}

export function SelectFilterMultipleDemo() {
  return (
    <Field className="w-full max-w-64">
      <SelectFilterProvider>
        <Select<Language, true> multiple items={languages}>
          <SelectLabel>Spoken languages</SelectLabel>
          <SelectTrigger>
            <SelectValue<Language, true>>{renderSelected}</SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectPortal>
            <SelectPositioner>
              <SelectPopup>
                <SelectInputGroup>
                  <span
                    aria-hidden
                    className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                  />
                  <SelectInput aria-label="Search languages" placeholder="e.g. Spanish" />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>No languages match</SelectEmpty>
                <SelectList>
                  {languages.map((language) => (
                    <SelectItem<Language> key={language.value} value={language.value}>
                      <SelectItemText>{language.label}</SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectList>
              </SelectPopup>
            </SelectPositioner>
          </SelectPortal>
        </Select>
      </SelectFilterProvider>
    </Field>
  )
}
