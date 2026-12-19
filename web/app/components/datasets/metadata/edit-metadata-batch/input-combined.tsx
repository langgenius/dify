'use client'
import { cn } from '@langgenius/dify-ui/cn'
import { Input } from '@langgenius/dify-ui/input'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'
import { memo } from 'react'
import Datepicker from '../base/date-picker'
import { DataType } from '../types'

type Props = {
  className?: string
  label: string
  type: DataType
  value: any
  onChange: (value: any) => void
  readOnly?: boolean
}

const InputCombined = ({
  className: configClassName,
  label,
  type,
  value,
  onChange,
  readOnly,
}: Props) => {
  if (type === DataType.time) {
    return (
      <Datepicker
        label={label}
        className="min-w-0 grow"
        value={value}
        onChange={onChange}
        readOnly={readOnly}
      />
    )
  }

  if (type === DataType.number) {
    return (
      <div className="grow text-[0]">
        <NumberField
          className="min-w-0"
          value={value}
          readOnly={readOnly}
          onValueChange={(value) => onChange(value ?? 0)}
        >
          <NumberFieldGroup>
            <NumberFieldInput
              aria-label={label}
              className={cn('h-6 grow p-0.5 text-xs', 'rounded-s-md')}
            />
            <NumberFieldControls className="overflow-hidden">
              <NumberFieldIncrement className="py-0" />
              <NumberFieldDecrement className="py-0" />
            </NumberFieldControls>
          </NumberFieldGroup>
        </NumberField>
      </div>
    )
  }
  return (
    <Input
      size="sm"
      aria-label={label}
      className={cn('grow', configClassName)}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      readOnly={readOnly}
    />
  )
}
export default memo(InputCombined)
