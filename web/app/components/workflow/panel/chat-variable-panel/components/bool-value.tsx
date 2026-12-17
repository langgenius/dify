'use client'
import { memo, useCallback } from 'react'
import OptionCard from '../../../nodes/_base/components/option-card'

type Props = {
  value: boolean
  disabled?: boolean
  onChange: (value: boolean) => void
}

const BoolValue = ({ value, onChange, disabled }: Props) => {
  const booleanValue = value
  const handleChange = useCallback(
    (newValue: boolean) => {
      return () => {
        onChange(newValue)
      }
    },
    [onChange],
  )

  return (
    <div className="flex w-full space-x-1">
      <OptionCard
        className="grow"
        disabled={disabled}
        selected={booleanValue}
        title="True"
        onSelect={handleChange(true)}
      />
      <OptionCard
        className="grow"
        disabled={disabled}
        selected={!booleanValue}
        title="False"
        onSelect={handleChange(false)}
      />
    </div>
  )
}
export default memo(BoolValue)
