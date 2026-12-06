'use client'

import { useMemo } from 'react'
import { useTranslation } from '#i18n'
import { FilterCombobox, FilterComboboxContent } from '@/app/components/base/filter-combobox'
import { useTags } from '../../hooks'
import { FilterTrigger } from './filter-trigger'

type TagsFilterProps = {
  value: string[]
  onChange: (tags: string[]) => void
}
const TagsFilter = ({ value, onChange }: TagsFilterProps) => {
  const { t } = useTranslation(['common', 'pluginTags'])
  const { tags, getTagLabel } = useTags()
  const options = useMemo(() => tags.map((tag) => ({ value: tag.name, label: tag.label })), [tags])
  const selectedLabels = value.map((tag) => getTagLabel(tag))
  const tagsLabel = t(($) => $['tag.tags'], { ns: 'common' })

  return (
    <FilterCombobox<string> options={options} value={value} onValueChange={onChange}>
      <FilterTrigger
        selectedLabels={selectedLabels}
        placeholder={tagsLabel}
        label={tagsLabel}
        clearLabel={t(($) => $.clearSelectedTags, {
          ns: 'pluginTags',
          tags: selectedLabels.join(', '),
        })}
        onClear={() => onChange([])}
      />
      <FilterComboboxContent
        label={tagsLabel}
        searchLabel={t(($) => $.searchTags, { ns: 'pluginTags' })}
        emptyText={t(($) => $['tag.noTag'], { ns: 'common' })}
      />
    </FilterCombobox>
  )
}

export default TagsFilter
