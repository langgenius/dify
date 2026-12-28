import type {
  AgentLogConversationItemResponse,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/agent/types.gen'
import type { AgentLogsSort } from './components/logs-table'
import { createSheetHandle, Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useQueryStates } from 'nuqs'
import { startTransition, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { Sort } from '@/app/components/base/sort'
import { APP_PAGE_LIMIT } from '@/config'
import { useDocLink } from '@/context/i18n'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { ExtensionSlot } from '@/extensions/slot'
import { agentLogLocationParsers } from '@/features/logs/agent-log-location'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { useLogIdentityOptions } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { isLogTimePeriodRestricted } from '@/features/logs/filters/log-time-range'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { LogPageTitle } from '@/features/logs/log-page-title'
import { LogPagination } from '@/features/logs/log-pagination'
import { useLogReadReceipts } from '@/features/logs/use-log-read-receipts'
import { useDisplayTimezone } from '@/hooks/use-display-timezone'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { AgentDetailSectionSurface } from '../section-surface'
import { AgentLogDetailPanel } from './components/log-detail-panel'
import { AgentLogsTable } from './components/logs-table'
import { AgentLogSourcePicker } from './components/source-picker'
import {
  agentLogPeriods,
  defaultAgentLogFilters,
  getAgentLogEndUser,
  toAgentLogQuery,
} from './log-filters'

type AgentLogsPageProps = {
  agentId: string
}

const agentIdentityOptionsApi = consoleQuery.agent.byAgentId.logs.identityOptions.get

export function AgentLogsPage({ agentId }: AgentLogsPageProps) {
  const { t } = useTranslation(['agentV2', 'appLog', 'common'])
  const title = t(($) => $.title, { ns: 'appLog' })
  useLogReadReceipts('agent', agentId)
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
  const [limit, setLimit] = useState(APP_PAGE_LIMIT)
  const [logSheet] = useState(() => createSheetHandle<AgentLogConversationItemResponse>())
  const [location, setLocation] = useQueryStates(agentLogLocationParsers)
  const linked = location.conversation_id !== null || location.message_id !== null
  const [rowOpen, setRowOpen] = useState(false)
  const popupRef = useRef<HTMLDivElement>(null)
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
      meta: { errorToast: false },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.agent.byAgentId.logs.get.key({
          input: { params: { agent_id: agentId } },
          type: 'query',
        }),
      ),
    }),
  )
  const logs = logsQuery.data?.data ?? []
  const currentLogs = logsQuery.isSuccess && !logsQuery.isPlaceholderData ? logs : undefined
  const linkedLog = linked
    ? currentLogs?.find(
        (log) =>
          log.conversation_id === location.conversation_id && log.source?.type !== 'workflow',
      )
    : undefined
  const listedIdentities = logs.flatMap((log): LogExportIdentityLabel[] => {
    const identities: LogExportIdentityLabel[] = []
    const endUser = getAgentLogEndUser(log)
    if (endUser) identities.push(endUser)
    if (log.account_id)
      identities.push({ id: log.account_id, label: log.account_id, source: 'account' })
    return identities
  })
  const { options: identityOptions, captureSnapshotIfUnfiltered } = useLogIdentityOptions({
    listedIdentities,
    hasSelectedIdentities: filters.identities.length > 0,
    isPlaceholderData: logsQuery.isPlaceholderData,
  })
  function updateFilters(changes: Partial<typeof filters>) {
    startTransition(() => {
      setPage(1)
      setFilters((previous) => ({ ...previous, ...changes }))
    })
  }
  const sourcePicker = {
    groups: logSourcesQuery.data?.groups ?? [],
    isLoading: logSourcesQuery.isPending,
    isError: logSourcesQuery.isError,
    onRetry: () => void logSourcesQuery.refetch(),
  }

  return (
    <AgentDetailSectionSurface panelClassName="overflow-y-auto px-3 lg:px-6">
      <header className="shrink-0 pt-3 pb-2">
        <LogPageTitle
          title={title}
          description={t(($) => $['agentDetail.logs.description'])}
          learnMoreHref={docLink('/use-dify/monitor/logs')}
          learnMoreLabel={t(($) => $['operation.learnMore'], { ns: 'common' })}
        />

        <div className="mt-4 flex min-w-0 flex-wrap items-center gap-2">
          {timezone && (
            <LogTimeRangePicker
              variant="toolbar"
              value={effectiveFilters}
              options={periodItems}
              timezone={timezone}
              allowCustom={allowCustom}
              onChange={({ period, customRange }) => updateFilters({ period, customRange })}
            />
          )}

          <AgentLogSourcePicker
            {...sourcePicker}
            variant="toolbar"
            value={filters.sources}
            onValueChange={(sources) => updateFilters({ sources })}
          />

          <LogIdentityField
            variant="toolbar"
            identityOptionsApi={agentIdentityOptionsApi}
            params={{ agent_id: agentId }}
            options={identityOptions}
            value={filters.identities}
            onValueChange={(identities) => {
              captureSnapshotIfUnfiltered(identities.length > 0)
              updateFilters({ identities })
            }}
          />

          <SearchInput
            aria-label={t(($) => $['agentDetail.logs.filters.search.label'])}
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
                startTransition(() => {
                  setPage(1)
                  setSort(nextSortValue)
                })
              }}
            />
          </div>

          {canExportLogs && timezone && (
            <div className="ms-auto shrink-0">
              <ExtensionSlot
                name="logs.agent.export"
                agentId={agentId}
                initialFilters={effectiveFilters}
                periodOptions={agentLogPeriods.map((period) => ({
                  value: period,
                  label: t(($) => $[`agentDetail.logs.filters.period.${period}`]),
                }))}
                buildQuery={(filters, tz, now) =>
                  toAgentLogQuery(filters as typeof effectiveFilters, tz, now)
                }
                renderSourcePicker={({ onValueChange, value }) => (
                  <AgentLogSourcePicker
                    {...sourcePicker}
                    variant="field"
                    value={value}
                    onValueChange={onValueChange}
                  />
                )}
                resolveSourceNames={(sourceIds) => {
                  const sourceOptions = sourcePicker.groups.flatMap((group) => group.sources ?? [])
                  return sourceIds.map(
                    (id) => sourceOptions.find((source) => source.id === id)?.app_name ?? id,
                  )
                }}
                identityOptions={identityOptions}
                planState={planState}
                timezone={timezone}
              />
            </div>
          )}
        </div>
      </header>

      <div className="min-h-40 min-w-0 flex-1 pt-2 pb-3">
        <AgentLogsTable
          agentId={agentId}
          logs={logsQuery.data}
          isPending={logsQuery.isPending}
          isPlaceholderData={logsQuery.isPlaceholderData}
          sort={sort}
          logSheet={logSheet}
          isError={logsQuery.isError && !logsQuery.isFetching}
          onRefresh={() => void logsQuery.refetch()}
        />
      </div>

      <Sheet
        handle={logSheet}
        open={linked || rowOpen}
        onOpenChange={(open) => {
          setRowOpen(open)
          if (!open && linked) void setLocation(null)
        }}
      >
        {({ payload }) => (
          <SheetContent ref={popupRef} initialFocus={popupRef} className="w-150">
            {linked ? (
              <AgentLogDetailPanel
                key={JSON.stringify([agentId, location])}
                agentId={agentId}
                log={{
                  conversation_id: location.conversation_id ?? '',
                  is_sub_agent: location.surface !== 'agent_app',
                }}
                targetMessageId={location.message_id ?? ''}
                linkedPage={currentLogs ? { log: linkedLog, timezone } : undefined}
              />
            ) : (
              payload && <AgentLogDetailPanel agentId={agentId} log={payload} />
            )}
          </SheetContent>
        )}
      </Sheet>

      <LogPagination
        page={page}
        limit={limit}
        total={logsQuery.data?.total}
        isPlaceholderData={logsQuery.isPlaceholderData}
        onPageChange={setPage}
        onLimitChange={setLimit}
      />
    </AgentDetailSectionSurface>
  )
}
