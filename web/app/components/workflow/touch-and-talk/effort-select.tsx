import type { atomWithStorage } from 'jotai/utils'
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
import { useAtom } from 'jotai'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import {
  useDefaultModel,
  useLanguage,
} from '@/app/components/header/account-setting/model-provider-page/hooks'
import { modelParameterRulesQueryOptions } from '@/app/components/header/account-setting/model-provider-page/utils'

export default function EffortSelect({
  preference,
}: {
  preference: ReturnType<typeof atomWithStorage<string>>
}) {
  const [effort, setEffort] = useAtom(preference)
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
      value={value}
      onValueChange={(next) => {
        if (next) setEffort(next)
      }}
    >
      <SelectTrigger size="sm" aria-label={label} className="me-auto w-auto text-text-secondary">
        <span className="me-1 text-text-tertiary">{label}</span>
        <SelectValue />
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
