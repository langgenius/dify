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
import { useRef } from 'react'
import { useTranslation } from '#i18n'
import { markMarketplaceSiteFilter } from '@/utils/marketplace-site-track'
import { useFilterTemplateLanguages } from '../atoms'
import { LANGUAGE_OPTIONS } from '../templates/template-language'

const LANGUAGE_ITEMS = LANGUAGE_OPTIONS.map((option) => ({
  value: option.value,
  label: option.nativeLabel,
}))

export default function CatalogLanguagesFilter() {
  const { t } = useTranslation(['plugin', 'common'])
  const [languages, setLanguages] = useFilterTemplateLanguages()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const selectedOptions = LANGUAGE_OPTIONS.filter((option) => languages.includes(option.value))
  const selectedNativeLabels = selectedOptions.map((option) => option.nativeLabel)
  const selectedCount = selectedOptions.length
  const languagesLabel = t(($) => $['marketplace.languages'], { ns: 'plugin' })
  const searchLabel = t(($) => $['marketplace.searchFilterLanguage'], { ns: 'plugin' })
  const summary = selectedNativeLabels.slice(0, 2).join(', ')
  const overflow = selectedCount > 2 ? `+${selectedCount - 2}` : ''

  const handleLanguagesChange = (next: string[]) => {
    const addedLanguage = next.find((language) => !languages.includes(language))
    const removedLanguage = languages.find((language) => !next.includes(language))
    markMarketplaceSiteFilter({
      filter_type: 'language',
      selection_mode: 'multi',
      filter_value: addedLanguage ?? removedLanguage ?? next.at(-1) ?? '',
      selected_values: next,
    })
    // Server-rendered template results read `languages` from the URL, so this
    // update must notify the App Router instead of only rewriting history.
    setLanguages(next.length ? next : null, { shallow: false })
  }

  return (
    <SelectFilterProvider>
      <Select<string, true>
        multiple
        items={LANGUAGE_ITEMS}
        value={languages}
        onValueChange={handleLanguagesChange}
      >
        <div className="relative inline-flex h-8 shrink-0 items-center">
          <SelectTrigger
            ref={triggerRef}
            aria-label={
              selectedCount
                ? [summary, overflow, languagesLabel].filter(Boolean).join(' ')
                : languagesLabel
            }
            className={cn(
              'w-auto justify-start gap-1 bg-transparent px-2 py-1 text-text-tertiary select-none hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:-outline-offset-2 data-placeholder:text-text-tertiary',
              !!selectedCount &&
                'border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg pe-8 text-text-secondary shadow-xs shadow-shadow-shadow-3 hover:bg-components-button-secondary-bg-hover focus-visible:bg-components-button-secondary-bg-hover data-popup-open:bg-components-button-secondary-bg-hover',
              !selectedCount && 'data-popup-open:bg-state-base-hover',
            )}
          >
            <span className="py-0.5">
              <span
                aria-hidden="true"
                className={cn(
                  'i-ri-global-line block size-4',
                  !!selectedCount && 'text-text-secondary',
                )}
              />
            </span>
            <SelectValue<string, true> className="flex items-center gap-x-1 py-1 system-sm-medium">
              {() =>
                selectedCount ? (
                  <>
                    <span className="text-text-secondary">{summary}</span>
                    {overflow && (
                      <span className="system-xs-medium text-text-tertiary">{overflow}</span>
                    )}
                  </>
                ) : (
                  <span>{languagesLabel}</span>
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
                label: selectedNativeLabels.join(', '),
              })}
              className="absolute inset-e-1 focus-visible:-outline-offset-2"
              onClick={() => {
                handleLanguagesChange([])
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
          <SelectPositioner align="end" sideOffset={4} alignOffset={-6}>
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
                {LANGUAGE_OPTIONS.map((option) => (
                  <SelectItem<string>
                    key={option.value}
                    value={option.value}
                    label={
                      option.label === option.nativeLabel
                        ? option.nativeLabel
                        : `${option.nativeLabel} ${option.label}`
                    }
                  >
                    <SelectItemText>{option.nativeLabel}</SelectItemText>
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
