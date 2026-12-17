import type { ModerationConfig } from '@/models/debug'
import type { CodeBasedExtensionForm } from '@/service/console/code-based-extension-query'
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
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useLocale } from '#i18n'

type FormGenerationProps = {
  forms: CodeBasedExtensionForm[]
  value: ModerationConfig['config']
  onChange: (v: Record<string, string>) => void
}
const FormGeneration = ({ forms, value, onChange }: FormGenerationProps) => {
  const locale = useLocale()

  const handleFormChange = (type: string, v: string) => {
    onChange({ [type]: v })
  }

  return (
    <>
      {forms.map((form) => {
        const fieldValue = value?.[form.variable]
        const inputValue =
          typeof fieldValue === 'string' || typeof fieldValue === 'number' ? fieldValue : ''
        const selectOptions =
          form.type === 'select'
            ? form.options.map((option) => ({
                name: option.label[locale === 'zh-Hans' ? 'zh-Hans' : 'en-US'],
                value: option.value,
              }))
            : []
        const selectedOption =
          selectOptions.find((option) => option.value === value?.[form.variable]) ?? null

        return (
          <div key={form.variable} className="py-2">
            <div className="flex h-9 items-center text-sm font-medium text-text-primary">
              {locale === 'zh-Hans' ? form.label['zh-Hans'] : form.label['en-US']}
            </div>
            {form.type === 'text-input' && (
              <input
                aria-label={locale === 'zh-Hans' ? form.label['zh-Hans'] : form.label['en-US']}
                value={inputValue}
                className="block h-9 w-full appearance-none rounded-lg bg-components-input-bg-normal px-3 text-sm text-text-primary outline-hidden"
                placeholder={form.placeholder}
                onChange={(e) => handleFormChange(form.variable, e.target.value)}
              />
            )}
            {form.type === 'paragraph' && (
              <div className="relative">
                <Textarea
                  aria-label={locale === 'zh-Hans' ? form.label['zh-Hans'] : form.label['en-US']}
                  className="resize-none"
                  value={inputValue}
                  placeholder={form.placeholder}
                  onValueChange={(value) => handleFormChange(form.variable, value)}
                />
              </div>
            )}
            {form.type === 'select' && (
              <Select
                value={selectedOption?.value ?? null}
                onValueChange={(nextValue) =>
                  nextValue && handleFormChange(form.variable, nextValue)
                }
              >
                <SelectTrigger>
                  <SelectValue>{selectedOption?.name ?? form.placeholder ?? ''}</SelectValue>
                  <SelectIcon />
                </SelectTrigger>
                <SelectContent>
                  {selectOptions.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      <SelectItemText>{option.name}</SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
        )
      })}
    </>
  )
}

export default FormGeneration
