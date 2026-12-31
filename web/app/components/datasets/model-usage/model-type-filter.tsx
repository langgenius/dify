'use client'

import type { DatasetModelType } from '@dify/contracts/api/console/workspaces/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'

export type ModelTypeFilterValue = 'all' | DatasetModelType

type ModelTypeFilterProps = {
  value: ModelTypeFilterValue
  onValueChange: (value: ModelTypeFilterValue) => void
}

/**
 * Narrows the inventory to one model runtime. Both runtimes are plugin models a
 * provider can discontinue, so neither is the natural default; "all" keeps the
 * page useful before the operator knows which runtime is affected.
 */
export function ModelTypeFilter({ value, onValueChange }: ModelTypeFilterProps) {
  const { t } = useTranslation(['modelUsage'])

  const options = useMemo(
    () =>
      [
        {
          value: 'all',
          label: t(($) => $['knowledge.typeFilter.all']),
          iconClassName: 'i-ri-list-check-2',
        },
        {
          value: 'text-embedding',
          label: t(($) => $['kind.embedding']),
          iconClassName: 'i-ri-database-2-line',
        },
        {
          value: 'llm',
          label: t(($) => $['kind.summaryIndex']),
          iconClassName: 'i-ri-file-text-line',
        },
        {
          value: 'rerank',
          label: t(($) => $['kind.rerank']),
          iconClassName: 'i-ri-sort-desc',
        },
      ] satisfies { value: ModelTypeFilterValue; label: string; iconClassName: string }[],
    [t],
  )

  const isFiltered = value !== 'all'
  const filterLabel = t(($) => $['knowledge.typeFilter.label'])

  return (
    <Select<ModelTypeFilterValue>
      items={options}
      value={value}
      onValueChange={(nextValue) => {
        if (nextValue !== null) onValueChange(nextValue)
      }}
    >
      <SelectTrigger aria-label={filterLabel} className="w-auto">
        <SelectValue className="text-text-tertiary">
          {isFiltered ? undefined : filterLabel}
        </SelectValue>
      </SelectTrigger>
      <SelectContent className="w-55">
        {options.map((option) => (
          <SelectItem<ModelTypeFilterValue>
            key={option.value}
            value={option.value}
            className="gap-1"
          >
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
