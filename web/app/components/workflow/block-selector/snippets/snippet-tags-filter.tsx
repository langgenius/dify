import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
} from '@langgenius/dify-ui/select'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { filterTagOption } from '@/features/tag-management/tag-option'
import { consoleQuery } from '@/service/console'

type SnippetTagsFilterProps = {
  value: string[]
  onChange: (value: string[]) => void
}

const SnippetTagsFilter = ({ value, onChange }: SnippetTagsFilterProps) => {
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
  const tagsLabel = t(($) => $['tag.placeholder'], { ns: 'common' })
  const searchLabel = t(($) => $.searchTags, { ns: 'pluginTags' })

  return (
    <SelectFilterProvider filter={filterTagOption}>
      <Select<string, true>
        multiple
        value={value}
        onValueChange={(nextValue) => onChange(nextValue)}
      >
        <SelectTrigger
          aria-label={
            value.length
              ? `${tagsLabel} ${t(($) => $['dynamicSelect.selected'], { ns: 'common', count: value.length })}`
              : tagsLabel
          }
          className={cn(
            'me-1 h-7 gap-1 rounded-md select-none hover:bg-components-button-ghost-bg-hover focus-visible:-outline-offset-2',
            value.length
              ? 'w-auto border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg py-0.5 ps-1 pe-1.5 shadow-xs shadow-shadow-shadow-3 focus-visible:bg-components-button-secondary-bg data-popup-open:bg-components-button-secondary-bg data-popup-open:hover:bg-components-button-ghost-bg-hover'
              : 'w-7 justify-center bg-transparent p-0 focus-visible:bg-transparent data-popup-open:bg-state-base-hover',
          )}
        >
          <span
            className="i-custom-vender-line-financeAndECommerce-tag-01 size-4 text-text-tertiary"
            aria-hidden="true"
          />
          {value.length > 0 && (
            <span className="system-xs-medium text-text-secondary">{value.length}</span>
          )}
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner align="end" sideOffset={6}>
            <SelectPopup aria-label={tagsLabel} className="w-60">
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  enterKeyHint="search"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                />
                <SelectClear />
              </SelectInputGroup>
              <SelectEmpty>{t(($) => $['tag.noTag'], { ns: 'common' })}</SelectEmpty>
              <SelectList aria-label={tagsLabel} className="max-h-112">
                {tagList.map((tag) => (
                  <SelectItem<string> key={tag.id} value={tag.id}>
                    <SelectItemText title={tag.name}>{tag.name}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}

export default SnippetTagsFilter
