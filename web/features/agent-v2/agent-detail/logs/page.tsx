'use client'

import type { AgentLogConversationItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentLogsSort } from './components/logs-table'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import {
  Drawer,
  DrawerBackdrop,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import PageTitle from '@/app/components/app/log-annotation/page-title'
import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
} from '@/app/components/base/pagination'
import { SearchInput } from '@/app/components/base/search-input'
import { Sort } from '@/app/components/base/sort'
import { useDocLink } from '@/context/i18n'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { useLogExportDownloadErrorNotice } from '@/features/log-export/use-log-export'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { useLogIdentityOptions } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { isLogTimePeriodRestricted } from '@/features/logs/filters/log-time-range'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { useDisplayTimezone } from '@/hooks/use-display-timezone'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { AgentDetailSectionSurface } from '../section-surface'
import { AgentLogDetailPanel } from './components/log-detail-panel'
import { AgentLogsTable } from './components/logs-table'
import { AgentLogSourcePicker } from './components/source-picker'
import { AgentLogExportDialog } from './log-export-dialog'
import { agentLogPeriods, defaultAgentLogFilters, toAgentLogQuery } from './log-filters'

type AgentLogsPageProps = {
  agentId: string
}

const agentIdentityOptionsApi = consoleQuery.agent.byAgentId.logs.identityOptions.get

export function AgentLogsPage({ agentId }: AgentLogsPageProps) {
  const { t } = useTranslation(['agentV2', 'appLog'])
  useLogExportDownloadErrorNotice()
  const docLink = useDocLink()
  const canExportLogs = useAtomValue(isCurrentWorkspaceManagerAtom)
  const timezone = useDisplayTimezone()
  const planState = useCloudSandboxPlanStatus()
  const allowCustom = !isLogTimePeriodRestricted(planState)
  const [filters, setFilters] = useState(defaultAgentLogFilters)
  const effectiveFilters =
    !allowCustom && filters.period === 'custom'
      ? { ...filters, period: defaultAgentLogFilters.period, customRange: undefined }
      : filters
  const [keyword, setKeyword] = useState('')
  const [sort, setSort] = useState<AgentLogsSort>({
    field: 'created_at',
    order: 'desc',
  })
  const [page, setPage] = useState(1)
  const [limit, setLimit] = useState(25)
  const [selectedLog, setSelectedLog] = useState<AgentLogConversationItemResponse>()
  const periodItems = agentLogPeriods.map((period) => ({
    value: period,
    label: t(($) => $[`agentDetail.logs.filters.period.${period}`]),
  }))
  const logSourcesQuery = useQuery(
    consoleQuery.agent.byAgentId.logSources.get.queryOptions({
      input: {
        params: {
          agent_id: agentId,
        },
      },
    }),
  )
  const logsQuery = useQuery(
    consoleQuery.agent.byAgentId.logs.get.queryOptions({
      input: timezone
        ? {
            params: {
              agent_id: agentId,
            },
            query: {
              ...toAgentLogQuery(effectiveFilters, timezone),
              page,
              limit,
              keyword: keyword.trim() || undefined,
              sort_by: sort.field,
              sort_order: sort.order,
            },
          }
        : skipToken,
      placeholderData: keepPreviousDataForKey(
        consoleQuery.agent.byAgentId.logs.get.key({
          input: { params: { agent_id: agentId } },
          type: 'query',
        }),
      ),
    }),
  )
  const logs = logsQuery.data?.data ?? []
  const listedIdentities = logs.flatMap(({ end_user_id, account_id }): LogIdentity[] => {
    const identities: LogIdentity[] = []
    if (end_user_id) identities.push({ id: end_user_id, label: end_user_id, source: 'end-user' })
    if (account_id) identities.push({ id: account_id, label: account_id, source: 'account' })
    return identities
  })
  const { options: identityOptions, captureSnapshotIfUnfiltered } = useLogIdentityOptions({
    listedIdentities,
    hasSelectedIdentities: filters.identities.length > 0,
    isPlaceholderData: logsQuery.isPlaceholderData,
  })
  const sourcePicker = {
    groups: logSourcesQuery.data?.groups ?? [],
    isLoading: logSourcesQuery.isPending,
    isError: logSourcesQuery.isError,
    onRetry: () => void logSourcesQuery.refetch(),
  }
  const total = logsQuery.data?.total ?? 0
  const totalPages = Math.max(Math.ceil(total / limit), 1)
  const currentPage = logsQuery.data?.page ?? page
  const closeLogDetail = () => {
    setSelectedLog(undefined)
    void logsQuery.refetch()
  }

  return (
    <AgentDetailSectionSurface
      label={t(($) => $['agentDetail.sections.logs'])}
      panelClassName="max-lg:overflow-y-auto"
    >
      <header className="shrink-0 px-3 pt-3 pb-2 lg:px-6">
        <PageTitle
          title={t(($) => $['agentDetail.logs.title'])}
          description={t(($) => $['agentDetail.logs.description'])}
          learnMoreHref={docLink('/use-dify/monitor/logs')}
          learnMoreLabel={t(($) => $['agentDetail.logs.learnMore'])}
        />

        <div className="mt-4 flex min-w-0 flex-wrap items-center gap-2">
          {timezone && (
            <LogTimeRangePicker
              variant="toolbar"
              value={effectiveFilters}
              options={periodItems}
              timezone={timezone}
              allowCustom={allowCustom}
              onChange={({ period, customRange }) => {
                setPage(1)
                setFilters((previous) => ({ ...previous, period, customRange }))
              }}
            />
          )}

          <AgentLogSourcePicker
            {...sourcePicker}
            value={filters.sources}
            onChange={(sources) => {
              setPage(1)
              setFilters((previous) => ({ ...previous, sources }))
            }}
          />

          <LogIdentityField
            variant="toolbar"
            identityOptionsApi={agentIdentityOptionsApi}
            params={{ agent_id: agentId }}
            options={identityOptions}
            value={filters.identities}
            onChange={(identities) => {
              captureSnapshotIfUnfiltered(identities.length > 0)
              setPage(1)
              setFilters((previous) => ({ ...previous, identities }))
            }}
          />

          <SearchInput
            aria-label={t(($) => $['agentDetail.logs.filters.search.label'])}
            clearIcon="circle"
            value={keyword}
            placeholder={t(($) => $['agentDetail.logs.filters.search.placeholder'])}
            className="max-w-50 min-w-24 flex-1"
            onValueChange={(nextKeyword) => {
              setPage(1)
              setKeyword(nextKeyword)
            }}
          />

          <div className="flex max-w-full min-w-0 items-center gap-3">
            <div className="hidden h-3.5 w-px shrink-0 bg-divider-regular sm:block" />
            <Sort
              value={sort}
              items={[
                {
                  value: 'created_at',
                  name: t(($) => $['table.header.time'], { ns: 'appLog' }),
                },
                {
                  value: 'updated_at',
                  name: t(($) => $['table.header.updatedTime'], { ns: 'appLog' }),
                },
              ]}
              onValueChange={(nextSortValue) => {
                setPage(1)
                setSort(nextSortValue)
              }}
            />
          </div>

          {canExportLogs && timezone && (
            <div className="ms-auto shrink-0">
              <AgentLogExportDialog
                agentId={agentId}
                currentFilters={effectiveFilters}
                sourcePicker={sourcePicker}
                identityOptions={identityOptions}
                planState={planState}
                timezone={timezone}
              />
            </div>
          )}
        </div>
      </header>

      <div className="min-h-40 flex-1 px-3 pt-2 pb-3 lg:min-h-0 lg:px-6">
        <AgentLogsTable
          agentId={agentId}
          logs={logs}
          status={logsQuery.status}
          isPlaceholderData={logsQuery.isPlaceholderData}
          selectedLogId={selectedLog?.id}
          sort={sort}
          onOpenLog={setSelectedLog}
          onRetry={() => {
            void logsQuery.refetch()
          }}
        />
      </div>

      <Drawer
        open={!!selectedLog}
        modal
        swipeDirection="right"
        onOpenChange={(open) => {
          if (!open) closeLogDetail()
        }}
      >
        <DrawerPortal>
          <DrawerBackdrop className="sm:bg-transparent" />
          <DrawerViewport>
            <DrawerPopup className="p-0! data-[swipe-direction=right]:top-16 data-[swipe-direction=right]:right-2 data-[swipe-direction=right]:bottom-3 data-[swipe-direction=right]:h-auto data-[swipe-direction=right]:w-full data-[swipe-direction=right]:max-w-150 data-[swipe-direction=right]:rounded-xl data-[swipe-direction=right]:ring-1">
              <DrawerContent>
                <AgentLogDetailPanel agentId={agentId} log={selectedLog} onClose={closeLogDetail} />
              </DrawerContent>
            </DrawerPopup>
          </DrawerViewport>
        </DrawerPortal>
      </Drawer>

      {total > 0 && (
        <Pagination
          page={currentPage}
          totalPages={totalPages}
          onPageChange={setPage}
          className="h-auto shrink-0 px-3 py-3 lg:h-14 lg:px-6"
        >
          <PaginationContent className="max-lg:grid-cols-1 max-lg:justify-items-start">
            <PaginationNavigation>
              <PaginationPrevious />
              <PaginationPageJump />
              <PaginationNext />
            </PaginationNavigation>
            <PaginationPageList className="max-lg:hidden" />
            <PaginationPageSize
              value={limit}
              options={[10, 25, 50]}
              onValueChange={(nextLimit) => {
                setPage(1)
                setLimit(nextLimit)
              }}
              className="max-lg:col-start-1 max-lg:justify-self-start"
            />
          </PaginationContent>
        </Pagination>
      )}
    </AgentDetailSectionSurface>
  )
}
