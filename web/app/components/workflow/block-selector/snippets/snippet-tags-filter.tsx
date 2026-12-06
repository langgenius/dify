import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { ComboboxTrigger } from '@langgenius/dify-ui/combobox'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { FilterCombobox, FilterComboboxContent } from '@/app/components/base/filter-combobox'
import { consoleQuery } from '@/service/console'

type SnippetTagsFilterProps = {
  embedded?: boolean
  value: string[]
  onChange: (value: string[]) => void
}

const SnippetTagsFilter = ({ embedded = false, value, onChange }: SnippetTagsFilterProps) => {
  const { t } = useTranslation(['common', 'pluginTags'])

  const { data: tagList = [] } = useQuery(
    consoleQuery.tags.get.queryOptions({
      input: {
        query: {
          type: 'snippet',
        },
      },
    }),
  )

  const options = useMemo(
    () => tagList.map((tag) => ({ value: tag.id, label: tag.name })),
    [tagList],
  )
  const placeholder = t(($) => $['tag.placeholder'], { ns: 'common' })

  return (
    <FilterCombobox options={options} value={value} onValueChange={onChange}>
      <ComboboxTrigger
        aria-label={value.length ? `${value.length} ${placeholder}` : placeholder}
        render={
          <Button
            variant="ghost"
            size="small"
            className={cn(
              'relative text-text-tertiary select-none focus-visible:-outline-offset-2',
              embedded
                ? 'me-1 h-7 rounded-md'
                : 'h-8 min-w-8 rounded-lg border-[0.5px] border-components-panel-border bg-components-input-bg-normal px-2',
              embedded && !value.length && 'size-7 min-h-0 p-0',
              embedded &&
                value.length > 0 &&
                'border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg py-0.5 ps-1 pe-1.5 shadow-xs shadow-shadow-shadow-3',
              !embedded && 'hover:bg-components-input-bg-hover',
              embedded &&
                !value.length &&
                'data-popup-open:bg-state-base-hover data-popup-open:hover:bg-components-button-ghost-bg-hover',
              !embedded &&
                'data-popup-open:border-components-input-border-active data-popup-open:bg-components-input-bg-active data-popup-open:text-text-secondary data-popup-open:hover:bg-components-input-bg-hover',
              value.length > 0 && 'text-text-secondary',
            )}
          />
        }
      >
        <span
          className="i-custom-vender-line-financeAndECommerce-tag-01 size-4 text-text-tertiary"
          aria-hidden="true"
        />
        {value.length > 0 && (
          <span className="system-xs-medium text-text-secondary">{value.length}</span>
        )}
      </ComboboxTrigger>
      <FilterComboboxContent
        label={placeholder}
        searchLabel={t(($) => $.searchTags, { ns: 'pluginTags' })}
        emptyText={t(($) => $['tag.noTag'], { ns: 'common' })}
        align="end"
        sideOffset={6}
      />
    </FilterCombobox>
  )
}

export default SnippetTagsFilter
