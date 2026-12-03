'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { FC } from 'react'
import type { WorkflowLogQuery } from './log-filters'
import { Pagination } from '@langgenius/dify-ui/pagination'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import { useAtomValue } from 'jotai'
import * as React from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import EmptyElement from '@/app/components/app/log/empty-element'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { APP_PAGE_LIMIT } from '@/config'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { getBrowserTimezone, userTimezoneQueryOptions } from '@/features/account-profile/client'
import { useLogExportDownloadErrorNotice } from '@/features/log-export/use-log-export'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { useLogIdentityOptions } from '@/features/logs/filters/log-identity'
import {
  logDateRange,
  resolveLogTimePeriod,
  TIME_PERIOD_MAPPING,
} from '@/features/logs/filters/log-time-range'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import PageTitle from '../log-annotation/page-title'
import { ArchivedLogsNotice } from '../log/archived-logs-notice'
import { shouldShowArchivedLogsNotice } from '../log/archived-logs-notice-utils'
import { RetentionUpgradeNotice } from '../log/retention-upgrade-notice'
import Filter from './filter'
import List from './list'
import { buildWorkflowLogQuery, defaultWorkflowLogQueryParams } from './list-query'
import { getWorkflowLogIdentities, useWorkflowLogFilterOptions } from './log-filters'
import { WorkflowLogExportDialog } from './workflow-log-export-dialog'

export type ILogsProps = {
  appDetail: AppDetailWithSite
}

const Logs: FC<ILogsProps> = ({ appDetail }) => {
  const { t } = useTranslation(['appLog', 'common'])
  useLogExportDownloadErrorNotice()
  const { data: accountTimezone, isError: isTimezoneError } = useQuery(userTimezoneQueryOptions())
  const timezone = accountTimezone ?? (isTimezoneError ? getBrowserTimezone() : undefined)
  const [queryParams, setQueryParams] = useState<WorkflowLogQuery>(defaultWorkflowLogQueryParams)
  const [currPage, setCurrPage] = React.useState<number>(0)
  const cloudSandboxPlanState = useCloudSandboxPlanStatus()
  const filterOptions = useWorkflowLogFilterOptions(cloudSandboxPlanState)
  const canExportLogs = useAtomValue(isCurrentWorkspaceManagerAtom)
  const effectivePeriod = resolveLogTimePeriod(queryParams.period, cloudSandboxPlanState)
  const effectiveQueryParams = { ...queryParams, period: effectivePeriod }
  const debouncedQueryParams = useDebounce(queryParams, { wait: 500 })
  const requestQueryParams = {
    ...debouncedQueryParams,
    period: resolveLogTimePeriod(debouncedQueryParams.period, cloudSandboxPlanState),
  }
  const [limit, setLimit] = React.useState<number>(APP_PAGE_LIMIT)

  const query = timezone
    ? buildWorkflowLogQuery({
        requestQueryParams,
        page: currPage + 1,
        limit,
        timezone,
        planState: cloudSandboxPlanState,
      })
    : undefined

  const {
    data: workflowLogs,
    isPlaceholderData,
    refetch: mutate,
  } = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.get.queryOptions({
      input: query ? { params: { app_id: appDetail.id }, query } : skipToken,
      placeholderData: keepPreviousDataForKey(
        consoleQuery.apps.byAppId.workflowAppLogs.get.key({
          input: { params: { app_id: appDetail.id } },
          type: 'query',
        }),
      ),
    }),
  )
  const total = workflowLogs?.total
  const { options: identityOptions, captureSnapshotIfUnfiltered } = useLogIdentityOptions({
    listedIdentities: getWorkflowLogIdentities(workflowLogs?.data ?? []),
    hasSelectedIdentities: Boolean(
      queryParams.identities?.length || requestQueryParams.identities?.length,
    ),
    isPlaceholderData,
  })
  // An empty result kept from the previous filter says nothing about the next one.
  const isWaitingForLogs = total === undefined || (isPlaceholderData && total === 0)
  const totalPages = total ? Math.max(Math.ceil(total / limit), 1) : 1
  const customStart =
    effectivePeriod === 'custom' && timezone
      ? logDateRange('custom', cloudSandboxPlanState, timezone, queryParams.customRange)?.start
      : undefined
  const archiveCutoff = timezone && logDateRange('4', 'unrestricted', timezone)?.start
  const showArchivedLogsNotice =
    customStart && archiveCutoff
      ? customStart.isBefore(archiveCutoff, 'day')
      : shouldShowArchivedLogsNotice(effectivePeriod, TIME_PERIOD_MAPPING)

  function handleQueryParamsChange(next: WorkflowLogQuery) {
    captureSnapshotIfUnfiltered(Boolean(next.identities?.length))
    setCurrPage(0)
    setQueryParams(next)
  }

  return (
    <div className="flex h-full flex-col">
      <PageTitle
        title={t(($) => $.workflowTitle, { ns: 'appLog' })}
        description={t(($) => $.workflowSubtitle, { ns: 'appLog' })}
      />
      <div className="flex max-h-[calc(100%-16px)] flex-1 flex-col py-4">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <Filter
            appId={appDetail.id}
            queryParams={effectiveQueryParams}
            setQueryParams={handleQueryParamsChange}
            filterOptions={filterOptions}
            identityOptions={identityOptions}
            timezone={timezone}
          />
          {canExportLogs && timezone && (
            <div className="ms-auto shrink-0">
              <WorkflowLogExportDialog
                appId={appDetail.id}
                appName={appDetail.name}
                filterOptions={filterOptions}
                currentQueryParams={effectiveQueryParams}
                identityOptions={identityOptions}
                planState={cloudSandboxPlanState}
                timezone={timezone}
              />
            </div>
          )}
        </div>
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
