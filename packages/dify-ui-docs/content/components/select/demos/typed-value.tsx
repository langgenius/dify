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
import * as React from 'react'

const regions = [
  { label: 'US East (Virginia)', value: 'us-east' },
  { label: 'US West (Oregon)', value: 'us-west' },
  { label: 'Europe (Frankfurt)', value: 'eu-central' },
  { label: 'Europe (Ireland)', value: 'eu-west' },
  { label: 'Asia Pacific (Tokyo)', value: 'ap-northeast' },
  { label: 'Asia Pacific (Singapore)', value: 'ap-southeast' },
] as const

type Region = (typeof regions)[number]['value']

export function SelectTypedValueDemo() {
  const [region, setRegion] = React.useState<Region>('us-east')
  const regionLabel = regions.find((item) => item.value === region)?.label

  return (
    <div className="flex w-full max-w-64 flex-col gap-2">
      <Field>
        <Select<Region>
          items={regions}
          value={region}
          onValueChange={(value) => {
            if (value) setRegion(value)
          }}
        >
          <SelectLabel>Deployment region</SelectLabel>
          <SelectTrigger>
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {regions.map((item) => (
              <SelectItem<Region> key={item.value} value={item.value}>
                <SelectItemText>{item.label}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>
      <p aria-live="polite" className="system-xs-regular text-text-tertiary">
        Deploying to {regionLabel} (<code className="font-mono text-text-secondary">{region}</code>)
      </p>
    </div>
  )
}
