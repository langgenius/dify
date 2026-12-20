import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectGroupLabel,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import * as React from 'react'

type ModelOption = {
  label: string
  value: string
  disabled?: boolean
}

const providers: { name: string; models: ModelOption[] }[] = [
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
      { label: 'Claude Haiku (deprecated)', value: 'claude-haiku', disabled: true },
    ],
  },
  {
    name: 'Google',
    models: [
      { label: 'Gemini 2.5 Pro', value: 'gemini-2.5-pro' },
      { label: 'Gemini 2.5 Flash', value: 'gemini-2.5-flash' },
    ],
  },
]

const items = providers.flatMap((provider) => provider.models)

export function SelectGroupsDemo() {
  return (
    <Field className="w-full max-w-64">
      <Select items={items} defaultValue="gpt-5">
        <SelectLabel>Default model</SelectLabel>
        <SelectTrigger>
          <SelectValue />
          <SelectIcon />
        </SelectTrigger>
        <SelectContent>
          {providers.map((provider, index) => (
            <React.Fragment key={provider.name}>
              {index > 0 && <SelectSeparator />}
              <SelectGroup>
                <SelectGroupLabel>{provider.name}</SelectGroupLabel>
                {provider.models.map((model) => (
                  <SelectItem key={model.value} value={model.value} disabled={model.disabled}>
                    <SelectItemText>{model.label}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectGroup>
            </React.Fragment>
          ))}
        </SelectContent>
      </Select>
    </Field>
  )
}
