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

const deliveryOptions = [
  { label: 'Standard', arrival: 'in 3–5 days', value: 'standard' },
  { label: 'Express', arrival: 'in 1–2 days', value: 'express' },
  { label: 'Overnight', arrival: 'tomorrow', value: 'overnight' },
  { label: 'Store pickup', arrival: 'today after 4 PM', value: 'pickup' },
] as const

type Delivery = (typeof deliveryOptions)[number]['value']

export function SelectTypedValueDemo() {
  const [delivery, setDelivery] = React.useState<Delivery>('standard')
  const arrival = deliveryOptions.find((item) => item.value === delivery)?.arrival

  return (
    <div className="flex w-full max-w-64 flex-col gap-2">
      <Field>
        <Select<Delivery>
          items={deliveryOptions}
          value={delivery}
          onValueChange={(value) => {
            if (value) setDelivery(value)
          }}
        >
          <SelectLabel>Delivery</SelectLabel>
          <SelectTrigger>
            <SelectValue />
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {deliveryOptions.map((item) => (
              <SelectItem<Delivery> key={item.value} value={item.value}>
                <SelectItemText>{item.label}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>
      <p aria-live="polite" className="system-xs-regular text-text-tertiary">
        Arrives {arrival} (<code className="font-mono text-text-secondary">{delivery}</code>)
      </p>
    </div>
  )
}
