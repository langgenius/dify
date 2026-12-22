'use client'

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
} from '@langgenius/dify-ui/select'
import { useMemo } from 'react'
import { useTranslation } from '#i18n'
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
  const items = useMemo(() => tags.map((tag) => ({ value: tag.name, label: tag.label })), [tags])
  const allTags = t(($) => $.allTags, { ns: 'pluginTags' })
  const searchLabel = t(($) => $.searchTags, { ns: 'pluginTags' })
  const selectedLabels = value.flatMap((id) => tagsMap[id]?.label ?? [])
  const label = selectedLabels.join(', ') || allTags

  return (
    <SelectFilterProvider>
      <Select<string, true> multiple items={items} value={value} onValueChange={onValueChange}>
        {variant === 'labeled' ? (
          <LabeledTrigger tags={value} tagsMap={tagsMap} onTagsChange={onValueChange} />
        ) : (
          <CompactTagFilterTrigger
            selectedLabels={selectedLabels}
            selectedCount={value.length}
            label={label}
            clearLabel={t(($) => $.clearSelectedTags, { ns: 'pluginTags', tags: label })}
            onClear={() => onValueChange([])}
          />
        )}
        <SelectPortal>
          <SelectPositioner align="start" sideOffset={4} alignOffset={-6}>
            <SelectPopup aria-label={allTags} className="w-60">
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
              <SelectList aria-label={allTags} className="max-h-112">
                {tags.map((option) => (
                  <SelectItem<string> key={option.name} value={option.name} label={option.label}>
                    <SelectItemText title={option.label}>{option.label}</SelectItemText>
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
