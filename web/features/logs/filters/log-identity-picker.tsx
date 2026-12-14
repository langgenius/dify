import type { ProcedureUtils } from '@orpc/tanstack-query'
import type { LogIdentity } from './log-identity'
import type { ConsoleClientContext } from '@/service/console'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxClear,
  ComboboxEmpty,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxLabel,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxStatus,
  ComboboxTrigger,
  ComboboxValue,
} from '@langgenius/dify-ui/combobox'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { identityKey, MAX_LOG_IDENTITIES_PER_SOURCE } from './log-identity'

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
  const direction = useDirection()
  const fieldAnchorRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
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
  const isField = variant === 'field'
  const hasSelection = value.length > 0
  const selectedKeys = new Set(value.map(identityKey))
  const selectedBySource: Record<LogIdentity['source'], number> = { 'end-user': 0, account: 0 }
  for (const item of value) selectedBySource[item.source] += 1
  const limitReached =
    selectedBySource['end-user'] >= MAX_LOG_IDENTITIES_PER_SOURCE ||
    selectedBySource.account >= MAX_LOG_IDENTITIES_PER_SOURCE
  const label = t(($) => $['table.header.endUser'], { ns: 'appLog' })
  const allLabel = t(($) => $[isField ? 'export.identitiesAll' : 'status.all'], { ns: 'appLog' })
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })
  const selectedCountLabel = t(($) => $['dynamicSelect.selected'], {
    ns: 'common',
    count: value.length,
  })
  const visibleSelectedCount = isField
    ? filteredItems.filter((item) => selectedKeys.has(identityKey(item))).length
    : 0
  const allVisibleSelected =
    filteredItems.length > 0 && visibleSelectedCount === filteredItems.length
  const canSelectMoreVisible =
    isField &&
    filteredItems.some(
      (item) =>
        !selectedKeys.has(identityKey(item)) &&
        selectedBySource[item.source] < MAX_LOG_IDENTITIES_PER_SOURCE,
    )

  const summary =
    value.length === 0
      ? isField
        ? allLabel
        : label
      : value.length === 1
        ? value[0]!.label
        : selectedCountLabel

  function toggleVisibleIdentities() {
    if (allVisibleSelected || !canSelectMoreVisible) {
      const visibleKeys = new Set(filteredItems.map(identityKey))
      onChange(value.filter((item) => !visibleKeys.has(identityKey(item))))
    } else {
      onChange(clampIdentitiesPerSource(deduplicateIdentities([...value, ...filteredItems])))
    }
  }

  const searchBox = (
    <ComboboxInputGroup
      className={
        isField ? 'in-data-dify-combobox-popup:mx-3 in-data-dify-combobox-popup:mt-3' : undefined
      }
    >
      <span className="i-ri-search-line size-4 shrink-0 text-text-tertiary" aria-hidden />
      <ComboboxInput
        aria-label={searchLabel}
        aria-description={
          isField && hasSelection
            ? t(
                ($) =>
                  $[
                    direction === 'rtl'
                      ? 'export.identitySelectionHintRtl'
                      : 'export.identitySelectionHint'
                  ],
                {
                  ns: 'appLog',
                  selected: selectedCountLabel,
                },
              )
            : undefined
        }
        placeholder={isField ? t(($) => $['export.identitySearchPlaceholder']) : searchLabel}
        enterKeyHint="search"
      />
    </ComboboxInputGroup>
  )

  let statusMessage: string | undefined
  if (searching) {
    statusMessage = t(($) => $['dynamicSelect.loading'], { ns: 'common' })
  } else if (searchQuery.isError) {
    statusMessage = t(($) => $['dynamicSelect.error'], { ns: 'common' })
  } else if (limitReached) {
    statusMessage = t(($) => $['export.identitiesLimitReached'], {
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
      <div
        className={cn(
          isField ? 'flex flex-col gap-1' : 'w-fit max-w-full',
          !isField && hasSelection && 'max-w-58',
        )}
      >
        {isField && <ComboboxLabel>{label}</ComboboxLabel>}
        <div
          ref={isField ? fieldAnchorRef : undefined}
          className={cn(
            'flex h-8 w-full min-w-0 items-center gap-1 rounded-lg',
            isField || !hasSelection
              ? 'bg-components-input-bg-normal hover:bg-state-base-hover-alt has-data-popup-open:bg-state-base-hover-alt'
              : 'border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg text-text-secondary shadow-xs hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover has-data-popup-open:border-components-button-secondary-border-hover has-data-popup-open:bg-components-button-secondary-bg-hover',
            isField && 'text-components-input-text-filled',
            !isField && !hasSelection && 'text-text-tertiary',
            hasSelection && 'pe-1.5',
            disabled &&
              'cursor-not-allowed bg-components-input-bg-disabled text-components-input-text-disabled hover:bg-components-input-bg-disabled',
          )}
        >
          <ComboboxTrigger
            ref={isField ? triggerRef : undefined}
            aria-label={isField ? undefined : label}
            className={cn(
              'flex h-full min-w-0 flex-1 items-center gap-1 rounded-lg text-start system-sm-regular disabled:cursor-not-allowed',
              isField
                ? hasSelection
                  ? 'ps-3 pe-1'
                  : 'ps-3 pe-2'
                : hasSelection
                  ? 'ps-2 pe-0.5'
                  : 'px-2',
            )}
          >
            {!isField && (
              <span className="i-ri-user-line size-4 shrink-0 text-text-tertiary" aria-hidden />
            )}
            <span
              title={value.length === 1 ? summary : undefined}
              className="min-w-0 grow truncate"
            >
              {summary}
            </span>
            {!isField && !hasSelection && (
              <span className="shrink-0 system-sm-medium whitespace-nowrap">{allLabel}</span>
            )}
            {!hasSelection && <ComboboxIcon />}
          </ComboboxTrigger>
          {hasSelection && (
            <ComboboxClear
              tabIndex={isField ? 0 : -1}
              aria-label={t(($) => $['export.clearFilter'], { ns: 'appLog', label })}
              onClick={isField ? () => triggerRef.current?.focus() : undefined}
            >
              {isField ? (
                <span className="i-ri-close-circle-fill size-3.5" aria-hidden />
              ) : undefined}
            </ComboboxClear>
          )}
        </div>
      </div>
      <ComboboxPortal>
        <ComboboxPositioner anchor={isField ? fieldAnchorRef : undefined}>
          <ComboboxPopup aria-label={label}>
            {isField ? (
              <>
                <ComboboxValue<LogIdentity, true>>
                  {(selected) => (
                    <ComboboxChips
                      className="block shrink-0"
                      aria-label={selected?.length ? selectedCountLabel : undefined}
                    >
                      {searchBox}
                      {!!selected?.length && (
                        /* oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- Preserve native scrollbar dragging inside ComboboxChips. */
                        <div
                          className="flex max-h-20 flex-wrap items-start gap-1 overflow-y-auto px-3 py-2"
                          onMouseDown={(event) => {
                            if (event.target === event.currentTarget) event.stopPropagation()
                          }}
                        >
                          {selected.map((item) => (
                            <ComboboxChip
                              key={identityKey(item)}
                              className="gap-0.5 rounded-lg pe-1"
                              aria-description={t(($) => $['export.identityRemoveHint'])}
                            >
                              <span className="min-w-0 truncate">{item.label}</span>
                              <ComboboxChipRemove
                                aria-label={t(($) => $['export.removeIdentity'], {
                                  name: item.label,
                                })}
                              />
                            </ComboboxChip>
                          ))}
                        </div>
                      )}
                    </ComboboxChips>
                  )}
                </ComboboxValue>
                {filteredItems.length > 0 && (
                  <label className="mx-1 mt-1 flex min-h-8 shrink-0 items-center gap-2 border-y border-divider-subtle px-2 py-1.5 system-sm-medium text-text-secondary">
                    <Checkbox
                      checked={allVisibleSelected}
                      indeterminate={visibleSelectedCount > 0 && !allVisibleSelected}
                      disabled={
                        disabled ||
                        searching ||
                        (visibleSelectedCount === 0 && !canSelectMoreVisible)
                      }
                      onCheckedChange={toggleVisibleIdentities}
                    />
                    {t(($) => $['operation.selectAll'], { ns: 'common' })}
                  </label>
                )}
              </>
            ) : (
              searchBox
            )}
            {statusMessage ? <ComboboxStatus>{statusMessage}</ComboboxStatus> : null}
            {!searching && !searchQuery.isError && (
              <ComboboxEmpty>{t(($) => $['export.noIdentities'], { ns: 'appLog' })}</ComboboxEmpty>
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
                    className={isField ? 'grid-cols-[auto_minmax(0,1fr)]' : undefined}
                  >
                    {isField && (
                      <span
                        aria-hidden
                        className="flex size-4 shrink-0 items-center justify-center rounded-sm border border-components-checkbox-border bg-components-checkbox-bg-unchecked shadow-xs shadow-shadow-shadow-3 in-data-selected:border-transparent in-data-selected:bg-components-checkbox-bg in-data-selected:text-components-checkbox-icon"
                      >
                        <ComboboxItemIndicator className="ms-0 text-current">
                          <span className="i-ri-check-line size-3" />
                        </ComboboxItemIndicator>
                      </span>
                    )}
                    <ComboboxItemText>
                      {item.label}
                      {isField && (
                        <span className="text-text-tertiary">
                          {' · '}
                          {t(
                            ($) =>
                              $[
                                item.source === 'account'
                                  ? 'export.identityAccount'
                                  : 'export.identityEndUser'
                              ],
                          )}
                        </span>
                      )}
                    </ComboboxItemText>
                    {!isField && <ComboboxItemIndicator />}
                  </ComboboxItem>
                )
              }}
            </ComboboxList>
          </ComboboxPopup>
        </ComboboxPositioner>
      </ComboboxPortal>
    </Combobox>
  )
}
