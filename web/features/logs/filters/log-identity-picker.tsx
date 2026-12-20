import type {
  ConversationLogIdentitySearchResponse,
  GetAppsByAppIdChatConversationsIdentityOptionsData,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
import type { SelectProps } from '@langgenius/dify-ui/select'
import type { ProcedureUtils } from '@orpc/tanstack-query'
import type { ConsoleClientContext } from '@/service/console'
import { cn } from '@langgenius/dify-ui/cn'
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
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { identityKey, MAX_LOG_IDENTITIES_PER_SOURCE } from './log-identity'

type IdentitySearchProcedure<
  TParams extends Record<string, string>,
  TError = Error,
> = ProcedureUtils<
  ConsoleClientContext,
  {
    params: TParams
    query: GetAppsByAppIdChatConversationsIdentityOptionsData['query']
  },
  ConversationLogIdentitySearchResponse,
  TError
>

export type LogIdentityFieldProps<TParams extends Record<string, string>, TError = Error> = Pick<
  SelectProps<LogExportIdentityLabel, true>,
  'disabled'
> & {
  variant: 'toolbar' | 'field'
  identityOptionsApi: IdentitySearchProcedure<TParams, TError>
  params: TParams
  options: readonly LogExportIdentityLabel[]
  value: NonNullable<SelectProps<LogExportIdentityLabel, true>['value']>
  onValueChange: NonNullable<SelectProps<LogExportIdentityLabel, true>['onValueChange']>
}

const getIdentityLabel = (item: LogExportIdentityLabel) => item.label

const isSameIdentity = (item: LogExportIdentityLabel, selection: LogExportIdentityLabel) =>
  identityKey(item) === identityKey(selection)

function deduplicateIdentities(items: readonly LogExportIdentityLabel[]) {
  return [...new Map(items.map((item) => [identityKey(item), item])).values()]
}

function clampIdentitiesPerSource(items: readonly LogExportIdentityLabel[]) {
  const counts: Record<LogExportIdentityLabel['source'], number> = { 'end-user': 0, account: 0 }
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
  onValueChange,
  disabled,
}: LogIdentityFieldProps<TParams, TError>) {
  const { t } = useTranslation(['appLog', 'common'])
  const limitMessageId = useId()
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

  const remoteMatches = searchQuery.data?.data
  const allItems = useMemo(
    () => deduplicateIdentities([...options, ...value, ...(remoteMatches ?? [])]),
    [options, value, remoteMatches],
  )
  const selectItems = useMemo(
    () => allItems.map((item) => ({ value: item, label: item.label })),
    [allItems],
  )
  const localSearch = searchTerm.toLowerCase()
  const localMatches = searchTerm
    ? allItems.filter(
        ({ id, label }) =>
          id.toLowerCase().includes(localSearch) || label.toLowerCase().includes(localSearch),
      )
    : deduplicateIdentities([...options, ...value])
  const filteredItems = searchTerm
    ? deduplicateIdentities([...localMatches, ...(remoteMatches ?? [])])
    : localMatches

  const searching = searchTerm !== '' && (searchTerm !== keyword || searchQuery.isPending)
  const selectedKeys = new Set(value.map(identityKey))
  const selectedBySource: Record<LogExportIdentityLabel['source'], number> = {
    'end-user': 0,
    account: 0,
  }
  for (const item of value) selectedBySource[item.source] += 1
  const limitReached =
    selectedBySource['end-user'] >= MAX_LOG_IDENTITIES_PER_SOURCE ||
    selectedBySource.account >= MAX_LOG_IDENTITIES_PER_SOURCE

  const isField = variant === 'field'
  const label = t(($) => $['table.header.endUser'], { ns: 'appLog' })
  const placeholder = isField ? t(($) => $['filter.identitiesAll']) : label
  const hasSelection = value.length > 0
  const singleLabel = value.length === 1 ? value[0]!.label : undefined
  const selectedCountLabel = t(($) => $['dynamicSelect.selected'], {
    ns: 'common',
    count: value.length,
  })
  const summary = hasSelection ? (singleLabel ?? selectedCountLabel) : placeholder
  const triggerLabel = hasSelection ? `${label} ${summary}` : label

  const emptyMessage = searching
    ? t(($) => $['dynamicSelect.loading'], { ns: 'common' })
    : searchQuery.isError
      ? t(($) => $['dynamicSelect.error'], { ns: 'common' })
      : t(($) => $['filter.noIdentities'], { ns: 'appLog' })
  const showErrorBanner = filteredItems.length > 0 && !searching && searchQuery.isError
  const showLimitMessage =
    filteredItems.length > 0 && !searching && !searchQuery.isError && limitReached

  return (
    <SelectFilterProvider
      filter={null}
      autoHighlight
      value={search}
      onValueChange={(nextValue, eventDetails) => {
        if (eventDetails.isItemPress) {
          eventDetails.cancel()
          return
        }
        setSearch(nextValue)
      }}
    >
      <Select<LogExportIdentityLabel, true>
        multiple
        disabled={disabled}
        items={selectItems}
        value={value}
        onValueChange={(next, eventDetails) =>
          onValueChange(clampIdentitiesPerSource(next), eventDetails)
        }
        itemToStringLabel={getIdentityLabel}
        itemToStringValue={identityKey}
        isItemEqualToValue={isSameIdentity}
      >
        {isField ? <SelectLabel>{label}</SelectLabel> : null}
        <SelectTrigger
          aria-label={isField ? undefined : triggerLabel}
          className={
            isField
              ? undefined
              : cn(
                  'w-auto max-w-full min-w-0 gap-1 border-[0.5px] border-transparent px-2 data-placeholder:text-text-tertiary',
                  'not-data-placeholder:max-w-58 not-data-placeholder:not-data-disabled:border-components-button-secondary-border not-data-placeholder:not-data-disabled:bg-components-button-secondary-bg not-data-placeholder:not-data-disabled:text-text-secondary not-data-placeholder:not-data-disabled:shadow-xs not-data-placeholder:not-data-disabled:hover:border-components-button-secondary-border-hover not-data-placeholder:not-data-disabled:hover:bg-components-button-secondary-bg-hover not-data-placeholder:not-data-disabled:focus-visible:border-components-button-secondary-border-hover not-data-placeholder:not-data-disabled:focus-visible:bg-components-button-secondary-bg-hover not-data-placeholder:not-data-disabled:data-popup-open:border-components-button-secondary-border-hover not-data-placeholder:not-data-disabled:data-popup-open:bg-components-button-secondary-bg-hover',
                )
          }
        >
          {!isField ? (
            <span className="i-ri-user-line size-4 shrink-0 text-text-tertiary" aria-hidden />
          ) : null}
          <SelectValue<LogExportIdentityLabel, true>>{() => summary}</SelectValue>
          <SelectIcon />
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup
              aria-label={label}
              className={isField ? 'w-(--anchor-width)' : 'w-[min(26rem,var(--available-width))]'}
            >
              <SelectInputGroup>
                <span
                  aria-hidden
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  aria-label={t(($) => $['operation.search'], { ns: 'common' })}
                  placeholder={t(($) => $['filter.identitySearchPlaceholder'])}
                  enterKeyHint="search"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                />
                <SelectClear />
              </SelectInputGroup>
              {showErrorBanner ? (
                <div role="alert" className="px-3 pb-2 system-sm-regular text-text-tertiary">
                  {t(($) => $['dynamicSelect.error'], { ns: 'common' })}
                </div>
              ) : null}
              <div
                id={limitMessageId}
                role="status"
                className="px-3 pb-2 system-sm-regular text-text-tertiary empty:p-0"
              >
                {showLimitMessage
                  ? t(($) => $['filter.identitiesLimitReached'], {
                      ns: 'appLog',
                      limit: MAX_LOG_IDENTITIES_PER_SOURCE,
                    })
                  : null}
              </div>
              <SelectEmpty>{emptyMessage}</SelectEmpty>
              <SelectList aria-label={label} className="max-h-60">
                {filteredItems.map((item) => {
                  const key = identityKey(item)
                  const itemDisabled =
                    !selectedKeys.has(key) &&
                    selectedBySource[item.source] >= MAX_LOG_IDENTITIES_PER_SOURCE
                  return (
                    <SelectItem<LogExportIdentityLabel>
                      key={key}
                      value={item}
                      disabled={itemDisabled}
                      aria-describedby={
                        itemDisabled && showLimitMessage ? limitMessageId : undefined
                      }
                      className="h-auto min-h-8 py-1.5"
                    >
                      <SelectItemText className="flex items-start gap-1 whitespace-normal">
                        <span className="min-w-0 wrap-anywhere">{item.label}</span>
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
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  )
                })}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}
