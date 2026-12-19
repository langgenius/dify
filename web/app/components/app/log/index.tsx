'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryParam } from './log-filters'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { parseAsInteger, useQueryState } from 'nuqs'
import { startTransition, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { APP_PAGE_LIMIT } from '@/config'
import { useDocLink } from '@/context/i18n'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { useLogExportDownloadErrorNotice } from '@/features/log-export/use-log-export'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { useLogIdentityOptions } from '@/features/logs/filters/log-identity'
import { resolveLogTimePeriod } from '@/features/logs/filters/log-time-range'
import { LogPageTitle } from '@/features/logs/log-page-title'
import { LogPagination } from '@/features/logs/log-pagination'
import { useLogReadReceipts } from '@/features/logs/use-log-read-receipts'
import { useDisplayTimezone } from '@/hooks/use-display-timezone'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { ConversationLogExportDialog } from './conversation-log-export-dialog'
import Filter from './filter'
import List from './list'
import { buildAppLogQuery, defaultLogQueryParams, logsStateCache } from './list-query'
import { getLogIdentities, useLogFilterOptions } from './log-filters'
import { RetentionUpgradeNotice } from './retention-upgrade-notice'

type ILogsProps = {
  appDetail: AppDetailWithSite
}

const Logs = ({ appDetail }: ILogsProps) => {
  const { t, ready } = useTranslation(['appLog', 'common'], { useSuspense: false })
  useLogExportDownloadErrorNotice()
  const docLink = useDocLink()
  const [pageParam, setPageParam] = useQueryState('page', parseAsInteger)
  const page = Math.max(pageParam ?? 1, 1)
  const cloudSandboxPlanState = useCloudSandboxPlanStatus()
  const filterOptions = useLogFilterOptions(appDetail.id, cloudSandboxPlanState)
  const timezone = useDisplayTimezone()
  const canExportLogs = useAtomValue(isCurrentWorkspaceManagerAtom)
  const cachedState = logsStateCache.get(appDetail.id)
  const [queryParams, setQueryParams] = useState<QueryParam>(
    cachedState?.queryParams ?? defaultLogQueryParams,
  )
  const [appliedQueryParams, setAppliedQueryParams] = useState(queryParams)
  const [limit, setLimit] = useState(cachedState?.limit ?? APP_PAGE_LIMIT)

  const pageParamRef = useRef(pageParam)
  useEffect(() => {
    pageParamRef.current = pageParam
  }, [pageParam])
  const applyQueryParamsTimeout = useTimeout()

  const effectiveQueryParams = {
    ...queryParams,
    period: resolveLogTimePeriod(queryParams.period, cloudSandboxPlanState),
  }
  const requestQueryParams = {
    ...appliedQueryParams,
    period: resolveLogTimePeriod(appliedQueryParams.period, cloudSandboxPlanState),
  }
  const isChatMode = appDetail.mode !== 'completion'
  useLogReadReceipts(isChatMode ? 'chat' : 'completion', appDetail.id)

  const query = timezone
    ? buildAppLogQuery({
        requestQueryParams,
        page,
        limit,
        planState: cloudSandboxPlanState,
        timezone,
        isChatMode,
      })
    : undefined

  const chatQuery = useQuery(
    consoleQuery.apps.byAppId.chatConversations.get.queryOptions({
      input: isChatMode && query ? { params: { app_id: appDetail.id }, query } : skipToken,
      meta: { errorToast: false },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.apps.byAppId.chatConversations.get.key({
          input: { params: { app_id: appDetail.id } },
          type: 'query',
        }),
      ),
    }),
  )

  const completionQuery = useQuery(
    consoleQuery.apps.byAppId.completionConversations.get.queryOptions({
      input: !isChatMode && query ? { params: { app_id: appDetail.id }, query } : skipToken,
      meta: { errorToast: false },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.apps.byAppId.completionConversations.get.key({
          input: { params: { app_id: appDetail.id } },
          type: 'query',
        }),
      ),
    }),
  )

  const {
    data: logs,
    isPlaceholderData,
    isError,
    isFetching,
    refetch,
  } = isChatMode ? chatQuery : completionQuery
  const {
    options: identityOptions,
    snapshot: identityOptionsBeforeFilter,
    captureSnapshotIfUnfiltered,
  } = useLogIdentityOptions({
    listedIdentities: getLogIdentities(logs?.data ?? []),
    hasSelectedIdentities: Boolean(
      queryParams.identities?.length || requestQueryParams.identities?.length,
    ),
    isPlaceholderData,
    initialSnapshot: cachedState?.identityOptionsBeforeFilter ?? [],
  })
  useEffect(() => {
    logsStateCache.set(appDetail.id, { queryParams, limit, identityOptionsBeforeFilter })
  }, [appDetail.id, queryParams, limit, identityOptionsBeforeFilter])

  const handleQueryParamsChange = (next: QueryParam) => {
    captureSnapshotIfUnfiltered(Boolean(next.identities?.length))
    setQueryParams(next)
    applyQueryParamsTimeout.start(500, () => {
      startTransition(() => {
        setAppliedQueryParams(next)
        if (pageParamRef.current !== null) void setPageParam(null)
      })
    })
  }

  if (!ready) return null

  return (
    <div className="flex h-full flex-col overflow-y-auto px-3 pt-3 lg:px-6">
      <LogPageTitle
        title={t(($) => $.title, { ns: 'appLog' })}
        description={t(($) => $.description, { ns: 'appLog' })}
        learnMoreHref={docLink('/use-dify/monitor/logs')}
        learnMoreLabel={t(($) => $['operation.learnMore'], { ns: 'common' })}
      />
      <div className="flex shrink-0 flex-col pt-4">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          {timezone && (
            <Filter
              isChatMode={isChatMode}
              appId={appDetail.id}
              filterOptions={filterOptions}
              queryParams={effectiveQueryParams}
              timezone={timezone}
              setQueryParams={handleQueryParamsChange}
              identityOptions={identityOptions}
            />
          )}
          {canExportLogs && timezone && (
            <div className="ms-auto shrink-0">
              <ConversationLogExportDialog
                appId={appDetail.id}
                appName={appDetail.name}
                appMode={appDetail.mode}
                currentQueryParams={effectiveQueryParams}
                filterOptions={filterOptions}
                identityOptions={identityOptions}
                planState={cloudSandboxPlanState}
                timezone={timezone}
              />
            </div>
          )}
        </div>
        <RetentionUpgradeNotice />
      </div>
      <List
        logs={logs}
        appDetail={appDetail}
        isPlaceholderData={isPlaceholderData}
        isError={isError && !isFetching}
        onRefresh={() => void refetch()}
      />
      <LogPagination
        page={page}
        limit={limit}
        total={logs?.total}
        isPlaceholderData={isPlaceholderData}
        onPageChange={(nextPage) => void setPageParam(nextPage === 1 ? null : nextPage)}
        onLimitChange={setLimit}
      />
    </div>
  )
}

export default Logs
