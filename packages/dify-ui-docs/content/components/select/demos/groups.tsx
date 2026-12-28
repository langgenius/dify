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

type PaperSize = {
  label: string
  value: string
  disabled?: boolean
}

const families: { name: string; sizes: PaperSize[] }[] = [
  {
    name: 'ISO paper',
    sizes: [
      { label: 'A3', value: 'a3' },
      { label: 'A4', value: 'a4' },
      { label: 'A5', value: 'a5' },
    ],
  },
  {
    name: 'North American paper',
    sizes: [
      { label: 'Letter', value: 'letter' },
      { label: 'Legal', value: 'legal' },
      { label: 'Tabloid', value: 'tabloid' },
    ],
  },
  {
    name: 'Envelopes',
    sizes: [
      { label: 'DL', value: 'dl' },
      { label: 'C5', value: 'c5' },
      { label: 'No. 10 (tray empty)', value: 'no-10', disabled: true },
    ],
  },
]

const items = families.flatMap((family) => family.sizes)

export function SelectGroupsDemo() {
  return (
    <Field className="w-full max-w-64">
      <Select items={items} defaultValue="a4">
        <SelectLabel>Paper size</SelectLabel>
        <SelectTrigger>
          <SelectValue />
          <SelectIcon />
        </SelectTrigger>
        <SelectContent>
          {families.map((family, index) => (
            <React.Fragment key={family.name}>
              {index > 0 && <SelectSeparator />}
              <SelectGroup>
                <SelectGroupLabel>{family.name}</SelectGroupLabel>
                {family.sizes.map((size) => (
                  <SelectItem key={size.value} value={size.value} disabled={size.disabled}>
                    <SelectItemText>{size.label}</SelectItemText>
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
