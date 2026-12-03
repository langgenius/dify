import {
  Select,
  SelectContent,
  SelectGroup,
  SelectGroupLabel,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import * as React from 'react'

const providers = [
  {
    name: 'OpenAI',
    models: [
      { label: 'GPT-5', value: 'gpt-5' },
      { label: 'GPT-5 mini', value: 'gpt-5-mini' },
    ],
  },
  {
    name: 'Anthropic',
    models: [
      { label: 'Claude Opus', value: 'claude-opus' },
      { label: 'Claude Haiku', value: 'claude-haiku', disabled: true },
    ],
  },
]

const items = providers.flatMap((provider) => provider.models)

export function SelectGroupsDemo() {
  return (
    <Select items={items} defaultValue="gpt-5">
      <SelectTrigger aria-label="Model" className="w-64">
        <SelectValue />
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
  )
}
