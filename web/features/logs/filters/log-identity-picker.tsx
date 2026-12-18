import type { ProcedureUtils } from '@orpc/tanstack-query'
import type { LogIdentity } from './log-identity'
import type { ConsoleClientContext } from '@/service/console'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxItem,
  ComboboxItemText,
  ComboboxList,
  ComboboxStatus,
} from '@langgenius/dify-ui/combobox'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { identityKey, MAX_LOG_IDENTITIES_PER_SOURCE } from './log-identity'
import { LogMultiSelectContent, LogMultiSelectIndicator } from './log-multi-select'

type IdentitySearchProcedure<
  TParams extends Record<string, string>,
  TError = Error,
> = ProcedureUtils<
  ConsoleClientContext,
  { params: TParams; query: { keyword: string } },
  { data: LogIdentity[] },
  TError
>

function deduplicateIdentities(items: LogIdentity[]) {
  return [...new Map(items.map((item) => [identityKey(item), item])).values()]
}

function clampIdentitiesPerSource(items: LogIdentity[]) {
  const counts: Record<LogIdentity['source'], number> = { 'end-user': 0, account: 0 }
  return items.filter((item) => {
    if (counts[item.source] >= MAX_LOG_IDENTITIES_PER_SOURCE) return false
    counts[item.source] += 1
    return true
  })
}

export function LogIdentityField<TParams extends Record<string, string>, TError = Error>({
  variant,
  identityOptionsApi,
  params,
  options,
  value,
  onChange,
  disabled = false,
}: {
  variant: 'toolbar' | 'field'
  identityOptionsApi: IdentitySearchProcedure<TParams, TError>
  params: TParams
  options: LogIdentity[]
  value: LogIdentity[]
  onChange: (value: LogIdentity[]) => void
  disabled?: boolean
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const [search, setSearch] = useState('')
  const searchTerm = search.trim()
  const keyword = useDebouncedValue(searchTerm, 300)
  const canSearch = searchTerm !== '' && searchTerm === keyword

  const searchQuery = useQuery(
    identityOptionsApi.queryOptions({
      input: canSearch ? { params, query: { keyword } } : skipToken,
      meta: { errorToast: false },
      retry: false,
      refetchOnWindowFocus: false,
    }),
  )

  const remoteMatches = searchQuery.data?.data ?? []
  const allItems = deduplicateIdentities([...options, ...value, ...remoteMatches])
  const localSearch = searchTerm.toLowerCase()
  const localMatches = searchTerm
    ? allItems.filter(
        ({ id, label }) =>
          id.toLowerCase().includes(localSearch) || label.toLowerCase().includes(localSearch),
      )
    : deduplicateIdentities([...options, ...value])
  const filteredItems = searchTerm
    ? deduplicateIdentities([...localMatches, ...remoteMatches])
    : localMatches

  const searching = searchTerm !== '' && (searchTerm !== keyword || searchQuery.isPending)
  const selectedKeys = new Set(value.map(identityKey))
  const selectedBySource: Record<LogIdentity['source'], number> = { 'end-user': 0, account: 0 }
  for (const item of value) selectedBySource[item.source] += 1
  const limitReached =
    selectedBySource['end-user'] >= MAX_LOG_IDENTITIES_PER_SOURCE ||
    selectedBySource.account >= MAX_LOG_IDENTITIES_PER_SOURCE
  const label = t(($) => $['table.header.endUser'], { ns: 'appLog' })
  const visibleSelectedCount = filteredItems.filter((item) =>
    selectedKeys.has(identityKey(item)),
  ).length
  const allVisibleSelected =
    filteredItems.length > 0 && visibleSelectedCount === filteredItems.length
  const canSelectMoreVisible = filteredItems.some(
    (item) =>
      !selectedKeys.has(identityKey(item)) &&
      selectedBySource[item.source] < MAX_LOG_IDENTITIES_PER_SOURCE,
  )

  function toggleVisibleIdentities() {
    if (allVisibleSelected || !canSelectMoreVisible) {
      const visibleKeys = new Set(filteredItems.map(identityKey))
      onChange(value.filter((item) => !visibleKeys.has(identityKey(item))))
    } else {
      onChange(clampIdentitiesPerSource(deduplicateIdentities([...value, ...filteredItems])))
    }
  }

  let statusMessage: string | undefined
  if (searching) {
    statusMessage = t(($) => $['dynamicSelect.loading'], { ns: 'common' })
  } else if (searchQuery.isError) {
    statusMessage = t(($) => $['dynamicSelect.error'], { ns: 'common' })
  } else if (limitReached) {
    statusMessage = t(($) => $['filter.identitiesLimitReached'], {
      ns: 'appLog',
      limit: MAX_LOG_IDENTITIES_PER_SOURCE,
    })
  }

  return (
    <Combobox<LogIdentity, true>
      multiple
      autoHighlight
      disabled={disabled}
      items={allItems}
      filteredItems={filteredItems}
      filter={null}
      inputValue={search}
      onInputValueChange={(next, eventDetails) => {
        if (eventDetails.isItemPress) eventDetails.cancel()
        else setSearch(next)
      }}
      value={value}
      onValueChange={(next) => onChange(clampIdentitiesPerSource(next))}
      onOpenChange={(open, eventDetails) => {
        // Keep the search popup open when Enter is pressed with no highlighted item.
        if (
          !open &&
          eventDetails.reason === 'none' &&
          eventDetails.event instanceof KeyboardEvent &&
          eventDetails.event.key === 'Enter'
        ) {
          eventDetails.cancel()
          return
        }
        if (!open) setSearch('')
      }}
      itemToStringLabel={(item) => item.label}
      itemToStringValue={identityKey}
      isItemEqualToValue={(item, selection) => identityKey(item) === identityKey(selection)}
    >
      <LogMultiSelectContent
        variant={variant}
        label={label}
        placeholder={variant === 'field' ? t(($) => $['filter.identitiesAll']) : label}
        leftIcon={
          <span className="i-ri-user-line size-4 shrink-0 text-text-tertiary" aria-hidden />
        }
        searchLabel={t(($) => $['operation.search'], { ns: 'common' })}
        searchPlaceholder={t(($) => $['filter.identitySearchPlaceholder'])}
        value={value}
        getKey={identityKey}
        getLabel={(item) => item.label}
        disabled={disabled}
      >
        {filteredItems.length > 0 && (
          <label className="mx-1 mt-1 flex min-h-8 shrink-0 items-center gap-2 border-y border-divider-subtle px-2 py-1.5 system-sm-medium text-text-secondary">
            <Checkbox
              checked={allVisibleSelected}
              indeterminate={visibleSelectedCount > 0 && !allVisibleSelected}
              disabled={
                disabled || searching || (visibleSelectedCount === 0 && !canSelectMoreVisible)
              }
              onCheckedChange={toggleVisibleIdentities}
            />
            {t(($) => $['operation.selectAll'], { ns: 'common' })}
          </label>
        )}
        <ComboboxStatus>{statusMessage}</ComboboxStatus>
        {!searching && !searchQuery.isError && (
          <ComboboxEmpty>{t(($) => $['filter.noIdentities'], { ns: 'appLog' })}</ComboboxEmpty>
        )}
        <ComboboxList<LogIdentity> className="max-h-48">
          {(item) => {
            const key = identityKey(item)
            const itemDisabled =
              !selectedKeys.has(key) &&
              selectedBySource[item.source] >= MAX_LOG_IDENTITIES_PER_SOURCE
            return (
              <ComboboxItem<LogIdentity>
                key={key}
                value={item}
                disabled={itemDisabled}
                className="grid-cols-[auto_minmax(0,1fr)]"
              >
                <LogMultiSelectIndicator />
                <ComboboxItemText className="flex items-center gap-1">
                  <span className="min-w-0 truncate">{item.label}</span>
                  <span className="shrink-0 text-text-tertiary">
                    {'· '}
                    {t(
                      ($) =>
                        $[
                          item.source === 'account'
                            ? 'filter.identityAccount'
                            : 'filter.identityEndUser'
                        ],
                    )}
                  </span>
                </ComboboxItemText>
              </ComboboxItem>
            )
          }}
        </ComboboxList>
      </LogMultiSelectContent>
    </Combobox>
  )
}
