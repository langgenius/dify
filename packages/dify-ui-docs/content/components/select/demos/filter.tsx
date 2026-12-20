import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectGroup,
  SelectGroupLabel,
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
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'

const providers = [
  {
    name: 'OpenAI',
    models: [
      { label: 'GPT-5', value: 'gpt-5' },
      { label: 'GPT-5 mini', value: 'gpt-5-mini' },
      { label: 'o4-mini', value: 'o4-mini' },
    ],
  },
  {
    name: 'Anthropic',
    models: [
      { label: 'Claude Opus 4', value: 'claude-opus-4' },
      { label: 'Claude Sonnet 4', value: 'claude-sonnet-4' },
    ],
  },
  {
    name: 'Google',
    models: [
      { label: 'Gemini 2.5 Pro', value: 'gemini-2.5-pro' },
      { label: 'Gemini 2.5 Flash', value: 'gemini-2.5-flash' },
    ],
  },
  {
    name: 'DeepSeek',
    models: [
      { label: 'DeepSeek V3', value: 'deepseek-v3' },
      { label: 'DeepSeek R1', value: 'deepseek-r1' },
    ],
  },
]

const items = providers.flatMap((provider) => provider.models)

export function SelectFilterDemo() {
  return (
    <Field className="w-full max-w-64">
      <SelectFilterProvider>
        <Select items={items} defaultValue="gpt-5">
          <SelectLabel>Default model</SelectLabel>
          <SelectTrigger>
            <SelectValue />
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
                  <SelectInput aria-label="Search models" placeholder="e.g. Claude" />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>No models match</SelectEmpty>
                <SelectList>
                  {providers.map((provider, index) => (
                    <SelectGroup key={provider.name}>
                      {index > 0 && <SelectSeparator />}
                      <SelectGroupLabel>{provider.name}</SelectGroupLabel>
                      {provider.models.map((model) => (
                        <SelectItem key={model.value} value={model.value}>
                          <SelectItemText>{model.label}</SelectItemText>
                          <SelectItemIndicator />
                        </SelectItem>
                      ))}
                    </SelectGroup>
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
