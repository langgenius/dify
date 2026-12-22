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
import { useCategories } from '../../hooks'

type CategoriesFilterProps = {
  value: string[]
  onChange: (categories: string[]) => void
}
const CategoriesFilter = ({ value, onChange }: CategoriesFilterProps) => {
  const { t } = useTranslation(['plugin', 'common'])
  const { categories, categoriesMap } = useCategories()
  const items = useMemo(
    () => categories.map((category) => ({ value: category.name, label: category.label })),
    [categories],
  )
  const allCategories = t(($) => $.allCategories, { ns: 'plugin' })
  const categoriesLabel = t(($) => $.categories, { ns: 'plugin' })
  const searchLabel = t(($) => $.searchCategories, { ns: 'plugin' })
  const selectedLabels = value.map((category) => categoriesMap[category]?.label ?? category)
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
              selectedCount
                ? [summary, overflow, categoriesLabel].filter(Boolean).join(' ')
                : allCategories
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
                  allCategories
                )
              }
            </SelectValue>
            {!selectedCount && <SelectIcon />}
          </SelectTrigger>
          {!!selectedCount && (
            <IconButton
              variant="ghost"
              size="md"
              aria-label={t(($) => $.clearSearch, {
                ns: 'plugin',
                label: allCategories,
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
              <SelectEmpty>{t(($) => $.noData, { ns: 'common' })}</SelectEmpty>
              <SelectList>
                {categories.map((option) => (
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

export default CategoriesFilter
