import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import * as React from 'react'

const regions = [
  { label: 'US East', value: 'us-east' },
  { label: 'Europe West', value: 'eu-west' },
  { label: 'Asia Pacific', value: 'ap-southeast' },
] as const

type Region = (typeof regions)[number]['value']

export function SelectTypedValueDemo() {
  const [region, setRegion] = React.useState<Region>('us-east')
  const regionLabel = regions.find((item) => item.value === region)?.label

  return (
    <div className="flex flex-col items-start gap-2">
      <Select<Region>
        items={regions}
        value={region}
        onValueChange={(value) => {
          if (value) setRegion(value)
        }}
      >
        <SelectTrigger aria-label="Deployment region" className="w-64">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {regions.map((item) => (
            <SelectItem key={item.value} value={item.value}>
              <SelectItemText>{item.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <p className="system-xs-regular text-text-tertiary">Deploying to {regionLabel}</p>
    </div>
  )
}
