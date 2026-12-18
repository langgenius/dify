'use client'

import type { SelectChangeEventDetails } from '@langgenius/dify-ui/select'
import type { AppListUrlQuery } from './query-params'
import { cn } from '@langgenius/dify-ui/cn'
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
import { useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'

type AppPublishStatus = AppListUrlQuery['published']

type AppPublishFilterProps = {
  value: AppPublishStatus
  onValueChange: (value: AppPublishStatus, eventDetails: SelectChangeEventDetails) => void
}

export function AppPublishFilter({ value, onValueChange }: AppPublishFilterProps) {
  const { t } = useTranslation(['app', 'workflow'])

  const options = useMemo(
    () =>
      [
        {
          value: 'all',
          label: t(($) => $['types.all'], { ns: 'app' }),
          iconClassName: 'i-ri-list-check-2',
        },
        {
          value: 'published',
          label: t(($) => $['common.published'], { ns: 'workflow' }),
          iconClassName: 'i-ri-checkbox-circle-line',
        },
        {
          value: 'unpublished',
          label: t(($) => $['common.unpublished'], { ns: 'workflow' }),
          iconClassName: 'i-ri-draft-line',
        },
      ] satisfies { value: AppPublishStatus; label: string; iconClassName: string }[],
    [t],
  )

  const isFiltered = value !== 'all'
  const publishStatusLabel = t(($) => $['studio.filters.publishStatus'], { ns: 'app' })
  const scopeHint = t(($) => $['studio.filters.publishStatusScope'], { ns: 'app' })
  const scopeHintId = useId()

  return (
    <Select<AppPublishStatus>
      items={options}
      value={value}
      onValueChange={(nextValue, eventDetails) => {
        if (nextValue !== null) onValueChange(nextValue, eventDetails)
      }}
    >
      <span id={scopeHintId} className="sr-only">
        {scopeHint}
      </span>
      <SelectTrigger
        aria-label={publishStatusLabel}
        aria-describedby={scopeHintId}
        className="w-auto"
      >
        <SelectValue className="text-text-tertiary">
          {isFiltered ? undefined : publishStatusLabel}
        </SelectValue>
        <SelectIcon />
      </SelectTrigger>
      <SelectContent className="w-55">
        <div aria-hidden="true" className="px-2.5 pt-1.5 pb-1 system-xs-regular text-text-tertiary">
          {scopeHint}
        </div>
        {options.map((option) => (
          <SelectItem<AppPublishStatus> key={option.value} value={option.value} className="gap-1">
            <span
              aria-hidden
              className={cn('h-4 w-4 shrink-0 text-text-tertiary', option.iconClassName)}
            />
            <SelectItemText>{option.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
