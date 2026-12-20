import type {
  AgentLogSourceGroupResponse,
  AgentLogSourceListResponse,
  AgentLogSourceResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { SelectProps } from '@langgenius/dify-ui/select'
import type { TFunction } from 'i18next'
import type { SourceFilterValue } from '../log-filters'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectGroup,
  SelectGroupLabel,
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
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { LogSourceIcon } from './source-icon'

const getSourceGroupLabel = (group: AgentLogSourceGroupResponse, t: TFunction<['agentV2']>) => {
  if (group.type === 'webapp') return t(($) => $['agentDetail.logs.filters.source.webapp'])
  if (group.type === 'workflow') return t(($) => $['agentDetail.logs.filters.source.workflow'])
  return group.label
}

type AgentLogSourceGroup = Omit<AgentLogSourceGroupResponse, 'sources'> & {
  items: AgentLogSourceResponse[]
}

export type AgentLogSourcePickerProps = Pick<
  SelectProps<AgentLogSourceResponse['id'], true>,
  'disabled'
> & {
  variant: 'toolbar' | 'field'
  value: SourceFilterValue
  groups: AgentLogSourceListResponse['groups']
  isLoading: boolean
  isError: boolean
  onRetry: () => void
  onValueChange: NonNullable<SelectProps<AgentLogSourceResponse['id'], true>['onValueChange']>
}

export function AgentLogSourcePicker({
  variant,
  value,
  groups,
  isLoading,
  isError,
  disabled,
  onRetry,
  onValueChange,
}: AgentLogSourcePickerProps) {
  const { t } = useTranslation(['agentV2', 'common'])
  const isField = variant === 'field'
  const label = t(($) => $['agentDetail.logs.filters.source.label'])
  const placeholder = isField
    ? t(($) => $['agentDetail.monitoring.sources.all'])
    : t(($) => $['agentDetail.logs.filters.source.all'])

  const sourceGroups = useMemo<AgentLogSourceGroup[]>(
    () =>
      groups
        .map(({ sources, ...group }) => ({ ...group, items: sources ?? [] }))
        .filter((group) => group.items.length > 0),
    [groups],
  )
  const sourceById = useMemo(
    () =>
      new Map(sourceGroups.flatMap((group) => group.items).map((source) => [source.id, source])),
    [sourceGroups],
  )
  const unknownSelectedIds = useMemo(
    () => value.filter((id) => !sourceById.has(id)),
    [value, sourceById],
  )
  const sourceItems = useMemo(
    () => [
      ...unknownSelectedIds.map((id) => ({ value: id, label: id })),
      ...sourceGroups.flatMap((group) =>
        group.items.map((source) => ({ value: source.id, label: source.app_name })),
      ),
    ],
    [unknownSelectedIds, sourceGroups],
  )

  const hasSelection = value.length > 0
  const singleLabel = value.length === 1 ? sourceById.get(value[0]!)?.app_name : undefined
  const selectedCountLabel = t(($) => $['dynamicSelect.selected'], {
    ns: 'common',
    count: value.length,
  })
  const summary = hasSelection ? (singleLabel ?? selectedCountLabel) : placeholder
  const triggerLabel = hasSelection ? `${label} ${summary}` : label

  return (
    <SelectFilterProvider autoHighlight>
      <Select<AgentLogSourceResponse['id'], true>
        multiple
        disabled={disabled}
        items={sourceItems}
        value={value}
        onValueChange={onValueChange}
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
            <span className="i-ri-apps-2-line size-4 shrink-0 text-text-tertiary" aria-hidden />
          ) : null}
          <SelectValue<AgentLogSourceResponse['id'], true>>{() => summary}</SelectValue>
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
                  aria-label={t(($) => $['agentDetail.logs.filters.source.searchLabel'])}
                  placeholder={t(($) => $['agentDetail.logs.filters.source.searchPlaceholder'])}
                  enterKeyHint="search"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                />
                <SelectClear />
              </SelectInputGroup>
              {isError ? (
                <div className="flex items-center justify-between gap-2 px-3 pb-2">
                  <SelectEmpty className="p-0">
                    {t(($) => $['agentDetail.logs.filters.source.loadFailed'])}
                  </SelectEmpty>
                  <Button type="button" variant="secondary" size="sm" onClick={onRetry}>
                    {t(($) => $['operation.retry'], { ns: 'common' })}
                  </Button>
                </div>
              ) : (
                <SelectEmpty>
                  {isLoading
                    ? t(($) => $['agentDetail.logs.filters.source.loading'])
                    : t(($) => $['agentDetail.logs.filters.source.empty'])}
                </SelectEmpty>
              )}
              {!isLoading && !isError ? (
                <SelectList aria-label={label} className="max-h-48">
                  {unknownSelectedIds.map((id) => (
                    <SelectItem<AgentLogSourceResponse['id']>
                      key={id}
                      value={id}
                      label={id}
                      className="h-auto min-h-8 py-1.5"
                    >
                      <SelectItemText className="wrap-anywhere whitespace-normal">
                        {id}
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                  {sourceGroups.map((group) => (
                    <SelectGroup key={group.type}>
                      <SelectSeparator />
                      <SelectGroupLabel>{getSourceGroupLabel(group, t)}</SelectGroupLabel>
                      {group.items.map((source) => (
                        <SelectItem<AgentLogSourceResponse['id']>
                          key={source.id}
                          value={source.id}
                          label={source.app_name}
                          className="h-auto min-h-8 py-1.5"
                        >
                          <SelectItemText className="flex items-start gap-2 whitespace-normal">
                            <LogSourceIcon source={source} />
                            <span className="min-w-0 wrap-anywhere">{source.app_name}</span>
                          </SelectItemText>
                          <SelectItemIndicator />
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  ))}
                </SelectList>
              ) : null}
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}
