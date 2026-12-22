'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { WorkflowLogQuery } from './log-filters'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { startTransition, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { APP_PAGE_LIMIT } from '@/config'
import { useDocLink } from '@/context/i18n'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { useLogExportDownloadErrorNotice } from '@/features/log-export/use-log-export'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { useLogIdentityOptions } from '@/features/logs/filters/log-identity'
import {
  logDateRange,
  resolveLogTimePeriod,
  TIME_PERIOD_MAPPING,
} from '@/features/logs/filters/log-time-range'
import { LogPageTitle } from '@/features/logs/log-page-title'
import { LogPagination } from '@/features/logs/log-pagination'
import { useDisplayTimezone } from '@/hooks/use-display-timezone'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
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

const Logs = ({ appDetail }: ILogsProps) => {
  const { t } = useTranslation(['appLog', 'common'])
  useLogExportDownloadErrorNotice()
  const docLink = useDocLink()
  const timezone = useDisplayTimezone()
  const [queryParams, setQueryParams] = useState<WorkflowLogQuery>(defaultWorkflowLogQueryParams)
  const [page, setPage] = useState(1)
  const cloudSandboxPlanState = useCloudSandboxPlanStatus()
  const filterOptions = useWorkflowLogFilterOptions(cloudSandboxPlanState)
  const canExportLogs = useAtomValue(isCurrentWorkspaceManagerAtom)
  const effectivePeriod = resolveLogTimePeriod(queryParams.period, cloudSandboxPlanState)
  const effectiveQueryParams = { ...queryParams, period: effectivePeriod }
  const applyQueryParamsTimeout = useTimeout()
  const [appliedQueryParams, setAppliedQueryParams] = useState(queryParams)
  const requestQueryParams = {
    ...appliedQueryParams,
    period: resolveLogTimePeriod(appliedQueryParams.period, cloudSandboxPlanState),
  }
  const [limit, setLimit] = useState(APP_PAGE_LIMIT)

  const query = timezone
    ? buildWorkflowLogQuery({
        requestQueryParams,
        page,
        limit,
        timezone,
        planState: cloudSandboxPlanState,
      })
    : undefined

  const {
    data: workflowLogs,
    isPlaceholderData,
    isError,
    isFetching,
    refetch,
  } = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.get.queryOptions({
      input: query ? { params: { app_id: appDetail.id }, query } : skipToken,
      meta: { errorToast: false },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.apps.byAppId.workflowAppLogs.get.key({
          input: { params: { app_id: appDetail.id } },
          type: 'query',
        }),
      ),
    }),
  )
  const { options: identityOptions, captureSnapshotIfUnfiltered } = useLogIdentityOptions({
    listedIdentities: getWorkflowLogIdentities(workflowLogs?.data ?? []),
    hasSelectedIdentities: Boolean(
      queryParams.identities?.length || requestQueryParams.identities?.length,
    ),
    isPlaceholderData,
  })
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
    setQueryParams(next)
    applyQueryParamsTimeout.start(500, () => {
      startTransition(() => {
        setPage(1)
        setAppliedQueryParams(next)
      })
    })
  }

  return (
    <div className="flex h-full flex-col overflow-y-auto px-3 pt-3 lg:px-6">
      <LogPageTitle
        title={t(($) => $.title, { ns: 'appLog' })}
        description={t(($) => $.workflowSubtitle, { ns: 'appLog' })}
        learnMoreHref={docLink('/use-dify/monitor/logs')}
        learnMoreLabel={t(($) => $['operation.learnMore'], { ns: 'common' })}
      />
      <div className="flex shrink-0 flex-col pt-4">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          {timezone && (
            <Filter
              appId={appDetail.id}
              queryParams={effectiveQueryParams}
              setQueryParams={handleQueryParamsChange}
              filterOptions={filterOptions}
              identityOptions={identityOptions}
              timezone={timezone}
            />
          )}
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
      </div>
      <List
        logs={workflowLogs}
        appDetail={appDetail}
        isPlaceholderData={isPlaceholderData}
        isError={isError && !isFetching}
        onRefresh={() => void refetch()}
      />
      <LogPagination
        page={page}
        limit={limit}
        total={workflowLogs?.total}
        isPlaceholderData={isPlaceholderData}
        onPageChange={setPage}
        onLimitChange={setLimit}
      />
    </div>
  )
}

export default Logs
