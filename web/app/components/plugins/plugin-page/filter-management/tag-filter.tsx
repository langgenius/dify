'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectIcon,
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
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useTags } from '../../hooks'

type TagsFilterProps = {
  value: string[]
  onChange: (tags: string[]) => void
}
const TagsFilter = ({ value, onChange }: TagsFilterProps) => {
  const { t } = useTranslation(['common', 'pluginTags'])
  const { tags, getTagLabel } = useTags()
  const items = useMemo(() => tags.map((tag) => ({ value: tag.name, label: tag.label })), [tags])
  const tagsLabel = t(($) => $['tag.tags'], { ns: 'common' })
  const searchLabel = t(($) => $.searchTags, { ns: 'pluginTags' })
  const selectedLabels = value.map((tag) => getTagLabel(tag))
  const selectedCount = value.length
  const summary = selectedLabels.slice(0, 2).join(', ')
  const overflow = selectedCount > 2 ? `+${selectedCount - 2}` : ''
  const triggerRef = useRef<HTMLButtonElement>(null)

  return (
    <SelectFilterProvider>
      <Select<string, true> multiple items={items} value={value} onValueChange={onChange}>
        <div className="relative inline-flex h-8 items-center">
          <SelectTrigger
            ref={triggerRef}
            aria-label={
              selectedCount ? [summary, overflow, tagsLabel].filter(Boolean).join(' ') : tagsLabel
            }
            className={cn(
              'w-auto gap-0 px-2 py-1 text-text-tertiary select-none focus-visible:-outline-offset-2 data-placeholder:text-text-tertiary data-popup-open:bg-state-base-hover',
              !!selectedCount && 'pe-8 text-text-secondary',
            )}
          >
            <SelectValue<string, true> className="flex items-center p-1 system-sm-medium">
              {() =>
                selectedCount ? (
                  <>
                    <span>{summary}</span>
                    {overflow && (
                      <span className="ms-1 system-xs-medium text-text-tertiary">{overflow}</span>
                    )}
                  </>
                ) : (
                  tagsLabel
                )
              }
            </SelectValue>
            {!selectedCount && <SelectIcon />}
          </SelectTrigger>
          {!!selectedCount && (
            <IconButton
              variant="ghost"
              size="md"
              aria-label={t(($) => $.clearSelectedTags, {
                ns: 'pluginTags',
                tags: selectedLabels.join(', '),
              })}
              className="absolute inset-e-1 focus-visible:-outline-offset-2"
              onClick={() => {
                onChange([])
                triggerRef.current?.focus()
              }}
            >
              <span
                aria-hidden="true"
                className="i-ri-close-circle-fill size-4 text-text-quaternary"
              />
            </IconButton>
          )}
        </div>
        <SelectPortal>
          <SelectPositioner align="start" sideOffset={4}>
            <SelectPopup className="min-w-[min(max(var(--anchor-width),15rem),var(--available-width))]">
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  spellCheck={false}
                  enterKeyHint="search"
                />
                <SelectClear />
              </SelectInputGroup>
              <SelectEmpty>{t(($) => $['tag.noTag'], { ns: 'common' })}</SelectEmpty>
              <SelectList>
                {tags.map((option) => (
                  <SelectItem<string> key={option.name} value={option.name}>
                    <SelectItemText>{option.label}</SelectItemText>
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

export default TagsFilter
