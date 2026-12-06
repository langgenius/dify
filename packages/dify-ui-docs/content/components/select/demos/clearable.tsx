import {
  Select,
  SelectClear,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectTriggerGroup,
  SelectValue,
} from '@langgenius/dify-ui/select'
import * as React from 'react'

const environments = [
  { label: 'Production', value: 'production' },
  { label: 'Staging', value: 'staging' },
  { label: 'Development', value: 'development' },
] as const

const statuses = [
  { label: 'All statuses', value: 'all' },
  { label: 'Succeeded', value: 'succeeded' },
  { label: 'Failed', value: 'failed' },
] as const

type Environment = (typeof environments)[number]['value']
type Status = (typeof statuses)[number]['value']

export function SelectClearableDemo() {
  const [environment, setEnvironment] = React.useState<Environment | null>('production')
  const [status, setStatus] = React.useState<Status>('failed')

  return (
    <div className="flex w-full max-w-64 flex-col gap-4">
      <Select<Environment> items={environments} value={environment} onValueChange={setEnvironment}>
        <div className="flex flex-col gap-1">
          <SelectLabel>Environment</SelectLabel>
          <SelectTriggerGroup>
            <SelectTrigger>
              <SelectValue placeholder="All environments" />
            </SelectTrigger>
            <SelectClear aria-label="Clear environment" />
          </SelectTriggerGroup>
        </div>
        <SelectContent>
          {environments.map((item) => (
            <SelectItem<Environment> key={item.value} value={item.value}>
              <SelectItemText>{item.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <Select<Status>
        items={statuses}
        value={status}
        onValueChange={(nextValue) => {
          if (nextValue) setStatus(nextValue)
        }}
      >
        <div className="flex flex-col gap-1">
          <SelectLabel>Run status</SelectLabel>
          <SelectTriggerGroup>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectClear<Status> clearedValue="all" aria-label="Clear run status" />
          </SelectTriggerGroup>
        </div>
        <SelectContent>
          {statuses.map((item) => (
            <SelectItem<Status> key={item.value} value={item.value}>
              <SelectItemText>{item.label}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}
