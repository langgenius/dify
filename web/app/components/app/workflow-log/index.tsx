'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { FC } from 'react'
import type { QueryParam } from './list-query'
import { Pagination } from '@langgenius/dify-ui/pagination'
import { useQuery } from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import * as React from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import EmptyElement from '@/app/components/app/log/empty-element'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { APP_PAGE_LIMIT } from '@/config'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import PageTitle from '../log-annotation/page-title'
import { ArchivedLogsNotice } from '../log/archived-logs-notice'
import { shouldShowArchivedLogsNotice } from '../log/archived-logs-notice-utils'
import { resolveLogTimePeriod, useCloudSandboxPlanStatus } from '../log/cloud-sandbox-retention'
import { RetentionUpgradeNotice } from '../log/retention-upgrade-notice'
import { TIME_PERIOD_MAPPING } from '../log/time-period'
import Filter from './filter'
import List from './list'
import { buildWorkflowLogQuery, defaultWorkflowLogQueryParams } from './list-query'

export type ILogsProps = {
  appDetail: AppDetailWithSite
}

const Logs: FC<ILogsProps> = ({ appDetail }) => {
  const { t } = useTranslation(['appLog', 'common'])
  const { data: timezone } = useQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.timezone ?? undefined,
  })
  const [queryParams, setQueryParams] = useState<QueryParam>(defaultWorkflowLogQueryParams)
  const [currPage, setCurrPage] = React.useState<number>(0)
  const cloudSandboxPlanState = useCloudSandboxPlanStatus()
  const effectivePeriod = resolveLogTimePeriod(queryParams.period, cloudSandboxPlanState)
  const effectiveQueryParams = { ...queryParams, period: effectivePeriod }
  const debouncedQueryParams = useDebounce(queryParams, { wait: 500 })
  const [limit, setLimit] = React.useState<number>(APP_PAGE_LIMIT)

  const query = buildWorkflowLogQuery({
    requestQueryParams: { ...debouncedQueryParams, period: effectivePeriod },
    page: currPage + 1,
    limit,
    timezone,
    planState: cloudSandboxPlanState,
  })

  const {
    data: workflowLogs,
    isPlaceholderData,
    refetch: mutate,
  } = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.get.queryOptions({
      input: { params: { app_id: appDetail.id }, query },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.apps.byAppId.workflowAppLogs.get.key({
          input: { params: { app_id: appDetail.id } },
          type: 'query',
        }),
      ),
    }),
  )
  const total = workflowLogs?.total
  // An empty result kept from the previous filter says nothing about the next one.
  const isWaitingForLogs = total === undefined || (isPlaceholderData && total === 0)
  const totalPages = total ? Math.max(Math.ceil(total / limit), 1) : 1
  const showArchivedLogsNotice = shouldShowArchivedLogsNotice(
    effectiveQueryParams.period,
    TIME_PERIOD_MAPPING,
  )

  return (
    <div className="flex h-full flex-col">
      <PageTitle
        title={t(($) => $.workflowTitle, { ns: 'appLog' })}
        description={t(($) => $.workflowSubtitle, { ns: 'appLog' })}
      />
      <div className="flex max-h-[calc(100%-16px)] flex-1 flex-col py-4">
        <Filter queryParams={effectiveQueryParams} setQueryParams={setQueryParams} />
        <RetentionUpgradeNotice />
        {showArchivedLogsNotice && <ArchivedLogsNotice />}
        {/* workflow log */}
        {isWaitingForLogs ? (
          <LoadingPlaceholder className="h-full" />
        ) : total > 0 ? (
          <List
            logs={workflowLogs}
            appDetail={appDetail}
            isPlaceholderData={isPlaceholderData}
            onRefresh={mutate}
          />
        ) : (
          <EmptyElement appDetail={appDetail} />
        )}
        {/* Show Pagination only if the total is more than the limit */}
        {total && total > APP_PAGE_LIMIT ? (
          <Pagination
            page={currPage + 1}
            totalPages={totalPages}
            onPageChange={(page) => setCurrPage(page - 1)}
            labels={{
              previous: t(($) => $['pagination.previous'], { ns: 'common' }),
              next: t(($) => $['pagination.next'], { ns: 'common' }),
              editPageNumber: (page, totalPages) =>
                t(($) => $['pagination.editPageNumber'], { ns: 'common', page, totalPages }),
              pageNumberInput: t(($) => $['pagination.pageNumber'], { ns: 'common' }),
            }}
            pageSize={{
              value: limit,
              options: [10, 25, 50],
              onValueChange: setLimit,
              label: t(($) => $['pagination.perPage'], { ns: 'common' }),
              ariaLabel: t(($) => $['pagination.perPage'], { ns: 'common' }),
            }}
          />
        ) : null}
      </div>
    </div>
  )
}

export default Logs
