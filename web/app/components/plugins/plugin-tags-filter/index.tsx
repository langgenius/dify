'use client'

import { useMemo } from 'react'
import { useTranslation } from '#i18n'
import { FilterCombobox, FilterComboboxContent } from '@/app/components/base/filter-combobox'
import { useTags } from '@/app/components/plugins/hooks'
import { CompactTagFilterTrigger } from '@/features/tag-management/compact-tag-filter-trigger'
import LabeledTrigger from './labeled-trigger'

type PluginTagsFilterProps = {
  value: string[]
  onValueChange: (tags: string[]) => void
  variant?: 'compact' | 'labeled'
}
export function PluginTagsFilter({
  value,
  onValueChange,
  variant = 'compact',
}: PluginTagsFilterProps) {
  const { t } = useTranslation(['pluginTags', 'common'])
  const { tags, tagsMap } = useTags()
  const options = useMemo(() => tags.map((tag) => ({ value: tag.name, label: tag.label })), [tags])
  const tagsLabel = t(($) => $['tag.tags'], { ns: 'common' })
  const selectedLabels = value.flatMap((id) => tagsMap[id]?.label ?? [])
  return (
    <FilterCombobox options={options} value={value} onValueChange={onValueChange}>
      {variant === 'labeled' ? (
        <LabeledTrigger tags={value} tagsMap={tagsMap} onTagsChange={onValueChange} />
      ) : (
        <CompactTagFilterTrigger
          selectedLabels={selectedLabels}
          selectedCount={value.length}
          label={tagsLabel}
          unresolvedSummary={t(($) => $['dynamicSelect.selected'], {
            ns: 'common',
            count: value.length,
          })}
          clearLabel={t(($) => $.clearSelectedTags, {
            ns: 'pluginTags',
            tags: selectedLabels.join(', ') || t(($) => $.allTags, { ns: 'pluginTags' }),
          })}
          onClear={() => onValueChange([])}
        />
      )}
      <FilterComboboxContent
        label={tagsLabel}
        searchLabel={t(($) => $.searchTags, { ns: 'pluginTags' })}
        emptyText={t(($) => $['tag.noTag'], { ns: 'common' })}
        alignOffset={-6}
      />
    </FilterCombobox>
  )
}
