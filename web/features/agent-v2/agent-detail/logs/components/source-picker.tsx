import type {
  AgentLogSourceGroupResponse,
  AgentLogSourceResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { TFunction } from 'i18next'
import type { SourceFilterValue } from '../log-filters'
import { Button } from '@langgenius/dify-ui/button'
import {
  Combobox,
  ComboboxCollection,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxItem,
  ComboboxItemText,
  ComboboxList,
  ComboboxStatus,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  LogMultiSelectContent,
  LogMultiSelectIndicator,
} from '@/features/logs/filters/log-multi-select'
import { LogSourceIcon } from './source-icon'

const getSourceGroupLabel = (group: AgentLogSourceGroupResponse, t: TFunction<['agentV2']>) => {
  if (group.type === 'webapp') return t(($) => $['agentDetail.logs.filters.source.webapp'])
  if (group.type === 'workflow') return t(($) => $['agentDetail.logs.filters.source.workflow'])
  return group.label
}

const getSourceLabel = (source: AgentLogSourceResponse) => source.app_name

type AgentLogSourceComboboxGroup = Omit<AgentLogSourceGroupResponse, 'sources'> & {
  items: AgentLogSourceResponse[]
}

export function AgentLogSourcePicker({
  value,
  groups,
  isLoading,
  isError,
  disabled,
  showLabel,
  onRetry,
  onChange,
}: {
  value: SourceFilterValue
  groups: AgentLogSourceGroupResponse[]
  isLoading: boolean
  isError: boolean
  disabled?: boolean
  showLabel?: boolean
  onRetry: () => void
  onChange: (value: SourceFilterValue) => void
}) {
  const { t } = useTranslation(['agentV2', 'common'])
  const label = t(($) => $['agentDetail.logs.filters.source.label'])
  const placeholder = showLabel
    ? t(($) => $['agentDetail.monitoring.sources.all'])
    : t(($) => $['agentDetail.logs.filters.source.all'])
  const [inputValue, setInputValue] = useState('')
  const sourceGroups = useMemo<AgentLogSourceComboboxGroup[]>(
    () => groups.map(({ sources, ...group }) => ({ ...group, items: sources ?? [] })),
    [groups],
  )
  const sourceItems = useMemo(
    () =>
      createComboboxItems(sourceGroups, {
        getValue: (source) => source.id,
        getLabel: getSourceLabel,
      }),
    [sourceGroups],
  )
  const sourceById = useMemo(
    () =>
      new Map(sourceGroups.flatMap((group) => group.items).map((source) => [source.id, source])),
    [sourceGroups],
  )

  return (
    <Combobox<AgentLogSourceResponse['id'], true, AgentLogSourceResponse>
      multiple
      disabled={disabled}
      items={sourceItems}
      value={value}
      onValueChange={(nextValue) => {
        setInputValue('')
        onChange(nextValue)
      }}
      inputValue={inputValue}
      onInputValueChange={setInputValue}
    >
      <LogMultiSelectContent
        variant={showLabel ? 'field' : 'toolbar'}
        label={label}
        placeholder={placeholder}
        leftIcon={
          <span className="i-ri-apps-2-line size-4 shrink-0 text-text-tertiary" aria-hidden />
        }
        searchLabel={t(($) => $['agentDetail.logs.filters.source.searchLabel'])}
        searchPlaceholder={t(($) => $['agentDetail.logs.filters.source.searchPlaceholder'])}
        value={value}
        getKey={(id) => id}
        getLabel={(id) => sourceById.get(id)?.app_name}
        disabled={disabled}
      >
        <div className="flex items-center justify-center gap-2 px-3">
          <ComboboxStatus className="px-0 py-3">
            {isLoading
              ? t(($) => $['agentDetail.logs.filters.source.loading'])
              : isError
                ? t(($) => $['agentDetail.logs.filters.source.loadFailed'])
                : null}
          </ComboboxStatus>
          {isError && (
            <Button variant="secondary" size="small" onClick={onRetry}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
        </div>
        {!isLoading && !isError && (
          <ComboboxList<AgentLogSourceComboboxGroup> className="max-h-48">
            {(group) => (
              <ComboboxGroup<AgentLogSourceResponse> key={group.type} items={group.items}>
                <ComboboxGroupLabel>{getSourceGroupLabel(group, t)}</ComboboxGroupLabel>
                <ComboboxCollection<AgentLogSourceResponse>>
                  {(source) => (
                    <ComboboxItem<AgentLogSourceResponse['id']>
                      key={source.id}
                      value={source.id}
                      className="grid-cols-[auto_minmax(0,1fr)]"
                    >
                      <LogMultiSelectIndicator />
                      <ComboboxItemText className="flex items-center gap-2">
                        <LogSourceIcon source={source} />
                        <span className="min-w-0 truncate">{source.app_name}</span>
                      </ComboboxItemText>
                    </ComboboxItem>
                  )}
                </ComboboxCollection>
              </ComboboxGroup>
            )}
          </ComboboxList>
        )}
        <ComboboxEmpty>
          {!isLoading && !isError ? t(($) => $['agentDetail.logs.filters.source.empty']) : null}
        </ComboboxEmpty>
      </LogMultiSelectContent>
    </Combobox>
  )
}
