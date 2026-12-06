'use client'

import { useMemo } from 'react'
import { useTranslation } from '#i18n'
import { FilterCombobox, FilterComboboxContent } from '@/app/components/base/filter-combobox'
import { useCategories } from '../../hooks'
import { FilterTrigger } from './filter-trigger'

type CategoriesFilterProps = {
  value: string[]
  onChange: (categories: string[]) => void
}
const CategoriesFilter = ({ value, onChange }: CategoriesFilterProps) => {
  const { t } = useTranslation(['plugin', 'common'])
  const { categories, categoriesMap } = useCategories()
  const options = useMemo(
    () => categories.map((category) => ({ value: category.name, label: category.label })),
    [categories],
  )
  const allCategories = t(($) => $.allCategories, { ns: 'plugin' })
  const categoriesLabel = t(($) => $.categories, { ns: 'plugin' })

  return (
    <FilterCombobox<string> options={options} value={value} onValueChange={onChange}>
      <FilterTrigger
        selectedLabels={value.map((category) => categoriesMap[category]?.label ?? category)}
        placeholder={allCategories}
        label={categoriesLabel}
        clearLabel={t(($) => $.clearSearch, { ns: 'plugin', label: allCategories })}
        onClear={() => onChange([])}
      />
      <FilterComboboxContent
        label={categoriesLabel}
        searchLabel={t(($) => $.searchCategories, { ns: 'plugin' })}
        emptyText={t(($) => $.noData, { ns: 'common' })}
      />
    </FilterCombobox>
  )
}

export default CategoriesFilter
