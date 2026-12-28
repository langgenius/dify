import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import {
  useDefaultModel,
  useLanguage,
} from '@/app/components/header/account-setting/model-provider-page/hooks'
import { modelParameterRulesQueryOptions } from '@/app/components/header/account-setting/model-provider-page/query-options'
import { useStorageValue } from '@/utils/storage'
import { effortStorage } from './preference'

export default function EffortSelect({ className }: { className?: string }) {
  const id = useId()
  const effort = useStorageValue(effortStorage)
  const language = useLanguage()
  const { data: model } = useDefaultModel(ModelTypeEnum.textGeneration)
  const { data } = useQuery(
    modelParameterRulesQueryOptions({
      provider: model?.provider.provider,
      model: model?.model,
    }),
  )
  const rule = data?.data.find((item) => item.name === 'reasoning_effort')
  const options = rule?.options
  if (!rule || !options || options.length < 2) return null
  const label = rule.label[language] || rule.label.en_US
  const value = options.includes(effort)
    ? effort
    : options.includes('low')
      ? 'low'
      : typeof rule.default === 'string'
        ? rule.default
        : null
  return (
    <Select
      items={options.map((value) => ({ label: value, value }))}
      value={value}
      onValueChange={(next) => {
        if (next) effortStorage.set(next)
      }}
    >
      <SelectTrigger size="sm" aria-labelledby={`${id}-label ${id}-value`} className={className}>
        <span id={`${id}-label`} className="me-1 text-text-tertiary">
          {label}
        </span>
        <SelectValue id={`${id}-value`} />
        <SelectIcon />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option} value={option}>
            <SelectItemText>{option}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
