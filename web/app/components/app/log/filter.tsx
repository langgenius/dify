'use client'
import type { FC } from 'react'
import type { LogFilterOptions, QueryParam } from './log-filters'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import Chip from '@/app/components/base/chip'
import { SearchInput } from '@/app/components/base/search-input'
import { Sort } from '@/app/components/base/sort'
import { getBrowserTimezone } from '@/features/account-profile/client'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'

const identityOptionsApi = consoleQuery.apps.byAppId.chatConversations.identityOptions.get

type IFilterProps = {
  isChatMode?: boolean
  appId: string
  filterOptions: LogFilterOptions
  queryParams: QueryParam
  setQueryParams: (v: QueryParam) => void
  identityOptions?: LogIdentity[]
  timezone?: string
}

const Filter: FC<IFilterProps> = ({
  isChatMode,
  appId,
  filterOptions: { periods, annotations, hasAnnotationCount, clearedPeriod, allowCustom },
  queryParams,
  setQueryParams,
  identityOptions,
  timezone,
}: IFilterProps) => {
  const { t } = useTranslation(['appLog', 'common'])

  return (
    <>
      <LogTimeRangePicker
        variant="toolbar"
        value={queryParams}
        options={periods}
        onChange={(timeRange) => setQueryParams({ ...queryParams, ...timeRange })}
        timezone={timezone ?? getBrowserTimezone()}
        allowCustom={allowCustom}
        clearedPeriod={clearedPeriod}
      />
      <Chip
        className="min-w-37.5"
        panelClassName="w-[270px]"
        label={t(($) => $['table.header.status'], { ns: 'appLog' })}
        disabled={!hasAnnotationCount}
        showLeftIcon={false}
        value={queryParams.annotation_status || 'all'}
        onSelect={(item) => {
          setQueryParams({
            ...queryParams,
            annotation_status: item.value,
          })
        }}
        onClear={() => setQueryParams({ ...queryParams, annotation_status: 'all' })}
        items={annotations.map(({ value, label }) => ({ value, name: label }))}
      />
      {identityOptions && (
        <LogIdentityField
          variant="toolbar"
          identityOptionsApi={identityOptionsApi}
          params={{ app_id: appId }}
          options={identityOptions}
          value={queryParams.identities ?? []}
          onChange={(identities) => setQueryParams({ ...queryParams, identities })}
        />
      )}
      <SearchInput
        className="max-w-50 min-w-24 flex-1"
        value={queryParams.keyword ?? ''}
        placeholder={t(($) => $['operation.search'], { ns: 'common' })!}
        onValueChange={(value) => {
          setQueryParams({ ...queryParams, keyword: value })
        }}
      />
      {isChatMode && (
        <>
          <div className="h-3.5 w-px bg-divider-regular"></div>
          <Sort
            value={{
              field: queryParams.sort_by?.endsWith('updated_at') ? 'updated_at' : 'created_at',
              order: queryParams.sort_by?.startsWith('-') ? 'desc' : 'asc',
            }}
            items={[
              { value: 'created_at', name: t(($) => $['table.header.time'], { ns: 'appLog' }) },
              {
                value: 'updated_at',
                name: t(($) => $['table.header.updatedTime'], { ns: 'appLog' }),
              },
            ]}
            onValueChange={({ field, order }) => {
              setQueryParams({ ...queryParams, sort_by: order === 'desc' ? `-${field}` : field })
            }}
          />
        </>
      )}
    </>
  )
}

export default Filter
