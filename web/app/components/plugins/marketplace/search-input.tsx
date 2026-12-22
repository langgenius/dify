'use client'

import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { useTranslation } from '#i18n'
import { SearchInput, SearchInputClear } from '@/app/components/base/search-input'
import { useSearchInput } from '@/app/components/base/search-input/use-search-input'
import { PluginTagsFilter } from '../plugin-tags-filter'
import { useSearchPluginText } from './atoms'
import { useMarketplaceTagsFilter } from './use-marketplace-tags-filter'

export function MarketplaceSearchInput({ className }: { className?: string }) {
  const { t } = useTranslation(['common'])
  const [value, onValueChange] = useSearchPluginText()
  const label = t(($) => $['placeholder.search'], { ns: 'common' })

  return (
    <SearchInput
      value={value}
      onValueChange={onValueChange}
      aria-label={label}
      placeholder={label}
      size="lg"
      className={className}
    />
  )
}

export function MarketplacePluginSearch() {
  const { t } = useTranslation(['plugin'])
  const [value, onValueChange] = useSearchPluginText()
  const { tags, onTagsChange } = useMarketplaceTagsFilter()
  const { inputProps, canClear, clearProps } = useSearchInput({ value, onValueChange })
  const label = t(($) => $.searchPlugins, { ns: 'plugin' })

  return (
    // oxlint-disable-next-line shadcn/no-restyle -- The marketplace hero search is a raised search bar, not a form field size.
    <InputGroup className="rounded-xl p-1.5 shadow-md [&>input]:py-1.5 [&>input]:body-md-medium">
      <InputGroupInput
        {...inputProps}
        name="query"
        autoComplete="off"
        enterKeyHint="search"
        aria-label={label}
        placeholder={label}
      />
      <InputGroupAddon>
        <PluginTagsFilter value={tags} onValueChange={onTagsChange} variant="labeled" />
        <Separator decorative orientation="vertical" className="mx-1 h-3.5" />
      </InputGroupAddon>
      {canClear && (
        <InputGroupAddon align="inline-end">
          <SearchInputClear
            {...clearProps}
            aria-label={t(($) => $.clearSearch, { ns: 'plugin', label })}
          />
        </InputGroupAddon>
      )}
    </InputGroup>
  )
}
