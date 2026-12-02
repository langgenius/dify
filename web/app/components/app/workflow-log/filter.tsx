'use client'

import type { WorkflowLogFilterOptions, WorkflowLogQuery } from './log-filters'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import { useTranslation } from 'react-i18next'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import Chip from '@/app/components/base/chip'
import { SearchInput } from '@/app/components/base/search-input'
import { getBrowserTimezone } from '@/features/account-profile/client'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'

const identityOptionsApi = consoleQuery.apps.byAppId.workflowAppLogs.identityOptions.get

type IFilterProps = {
  appId: string
  queryParams: WorkflowLogQuery
  setQueryParams: (value: WorkflowLogQuery) => void
  filterOptions: WorkflowLogFilterOptions
  identityOptions: LogIdentity[]
  timezone?: string
}

export default function Filter({
  appId,
  queryParams,
  setQueryParams,
  filterOptions,
  identityOptions,
  timezone,
}: IFilterProps) {
  const { t } = useTranslation(['appLog', 'common'])

  return (
    <>
      <Chip
        label={t(($) => $['table.header.status'], { ns: 'appLog' })}
        value={queryParams.status ?? 'all'}
        onSelect={({ value: status }) => {
          setQueryParams({ ...queryParams, status })
          trackEvent('workflow_log_filter_status_selected', {
            workflow_log_filter_status: status,
          })
        }}
        onClear={() => setQueryParams({ ...queryParams, status: 'all' })}
        items={filterOptions.statuses.map(({ value, label }) => ({ value, name: label }))}
      />
      <LogTimeRangePicker
        variant="toolbar"
        value={queryParams}
        options={filterOptions.periods}
        clearedPeriod={filterOptions.clearedPeriod}
        timezone={timezone ?? getBrowserTimezone()}
        allowCustom={filterOptions.allowCustom}
        onChange={({ period, customRange }) =>
          setQueryParams({ ...queryParams, period, customRange })
        }
      />
      <LogIdentityField
        variant="toolbar"
        identityOptionsApi={identityOptionsApi}
        params={{ app_id: appId }}
        options={identityOptions}
        value={queryParams.identities ?? []}
        onChange={(identities) => setQueryParams({ ...queryParams, identities })}
      />
      <SearchInput
        className="w-50"
        value={queryParams.keyword ?? ''}
        placeholder={t(($) => $['operation.search'], { ns: 'common' })}
        onValueChange={(keyword) => setQueryParams({ ...queryParams, keyword })}
      />
    </>
  )
}
