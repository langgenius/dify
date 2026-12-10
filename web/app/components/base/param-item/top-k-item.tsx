'use client'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { env } from '@/env'
import ParamItem from '.'

type Props = {
  className?: string
  value: number
  onChange: (key: string, value: number) => void
  enable: boolean
  disabled?: boolean
  max?: number
}

const VALUE_LIMIT = {
  default: 2,
  step: 1,
  min: 1,
}

const TopKItem = ({
  className,
  value,
  enable,
  onChange,
  disabled = false,
  max = env.NEXT_PUBLIC_TOP_K_MAX_VALUE,
}: Props) => {
  const { t } = useTranslation(['appDebug'])
  const handleParamChange = (key: string, value: number) => {
    let notOutRangeValue = Number.parseInt(value.toFixed(0))
    notOutRangeValue = Math.max(VALUE_LIMIT.min, notOutRangeValue)
    notOutRangeValue = Math.min(max, notOutRangeValue)
    onChange(key, notOutRangeValue)
  }
  return (
    <ParamItem
      className={className}
      id="top_k"
      name={t(($) => $['datasetConfig.top_k'], { ns: 'appDebug' })}
      tip={t(($) => $['datasetConfig.top_kTip'], { ns: 'appDebug' }) as string}
      {...VALUE_LIMIT}
      max={max}
      value={value}
      enable={enable}
      disabled={disabled}
      onChange={handleParamChange}
    />
  )
}
export default memo(TopKItem)
