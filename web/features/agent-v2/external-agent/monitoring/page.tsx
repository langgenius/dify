'use client'

import type { AgentMonitoringPeriod } from '../../agent-detail/monitoring/time-range-picker'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { TracingConfiguration } from '@/app/components/app/tracing/configuration'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import {
  currentWorkspaceAtom,
  currentWorkspaceLoadingAtom,
  isCurrentWorkspaceManagerAtom,
} from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { AgentMonitoringTimeRangePicker } from '../../agent-detail/monitoring/time-range-picker'
import { ExternalAgentRequestState } from '../request-state'
import { MonitoringAppsFilter } from './apps-filter'
import { MonitoringChart } from './chart'
import { getDefaultMonitoringPeriod, getMonitoringRows, getMonitoringWindow } from './data'

function MonitoringSession({ agentId, timezone }: { agentId: string; timezone: string }) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const canManageTracing = useAtomValue(isCurrentWorkspaceManagerAtom)
  const router = useRouter()
  const locale = useLocale()
  const docLink = useDocLink({ product: 'self-host' })
  const [period, setPeriod] = useState<AgentMonitoringPeriod>(() => getDefaultMonitoringPeriod())
  const [appId, setAppId] = useState('all')
  const monitoring = useQuery(
    consoleQuery.externalAgents.byAgentId.monitoring.get.queryOptions({
      input: {
        params: { agent_id: agentId },
        query: {
          ...getMonitoringWindow(period, timezone),
          ...(appId !== 'all' ? { app_id: appId } : {}),
        },
      },
      placeholderData: keepPreviousDataForKey(
        consoleQuery.externalAgents.byAgentId.monitoring.get.key({
          input: { params: { agent_id: agentId } },
          type: 'query',
        }),
      ),
      retry: false,
    }),
  )
  const status = getHttpErrorStatus(monitoring.error)
  const missing = status === 404 || status === 410
  const appIsUnavailable =
    appId !== 'all' &&
    (status === 403 ||
      (monitoring.isSuccess &&
        !monitoring.isPlaceholderData &&
        !monitoring.isFetching &&
        !monitoring.data.apps?.some((app) => app.id === appId && app.name)))
  if (appIsUnavailable) setAppId('all')

  useEffect(() => {
    if (missing) router.replace('/agents?agent_type=external')
  }, [missing, router])
  const formatNumber = useMemo(
    () => new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }),
    [locale],
  )
  const data = status === 403 ? undefined : monitoring.data
  const summary = data?.summary
  const rows = useMemo(() => (data ? getMonitoringRows(data) : []), [data])
  const value = (number: number | null | undefined) =>
    number === null || number === undefined ? '—' : formatNumber.format(number)
  const empty = summary?.calls === 0

  if (missing) return null

  return (
    <div className="my-1 me-1 flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto rounded-lg bg-linear-to-b from-background-gradient-bg-fill-chat-bg-1 to-background-gradient-bg-fill-chat-bg-2">
      <header className="px-6 py-4">
        <h1 className="system-xl-semibold text-text-primary">
          {t(($) => $['external.overview.monitoring'])}
        </h1>
        <p className="mt-1 system-sm-regular text-text-tertiary">
          {t(($) => $['external.monitoring.description'])}{' '}
          <TextLink href={docLink('/use-dify/monitor/analysis#external-agents')} target="_blank">
            {t(($) => $['operation.learnMore'], { ns: 'common' })}
          </TextLink>
        </p>
      </header>
      <div className="flex flex-col gap-8 px-6 pt-6 pb-12">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <AgentMonitoringTimeRangePicker value={period} onChange={setPeriod} />
            {data?.apps !== undefined && data.apps !== null && (
              <MonitoringAppsFilter apps={data.apps} value={appId} onChange={setAppId} />
            )}
          </div>
          <TracingConfiguration
            resource={{ kind: 'external-agent', agentId }}
            readOnly={!canManageTracing}
          />
        </div>
        <div
          className="grid min-w-0 grid-cols-1 gap-3 aria-busy:opacity-60 xl:grid-cols-2"
          aria-busy={monitoring.isPlaceholderData}
        >
          {monitoring.isPending ? (
            ['calls', 'reportedTokens', 'averageCallDuration', 'tokenReportingCoverage'].map(
              (metric) => (
                <LoadingPlaceholder
                  key={metric}
                  className="h-79 rounded-xl bg-components-chart-bg shadow-xs"
                />
              ),
            )
          ) : !summary ? (
            <div className="col-span-full">
              <ExternalAgentRequestState
                error={monitoring.error}
                retry={() => void monitoring.refetch()}
                retrying={monitoring.isFetching}
              />
            </div>
          ) : (
            <>
              <MonitoringChart
                metric="calls"
                summary={value(summary.calls)}
                rows={rows}
                empty={empty}
              />
              <MonitoringChart
                metric="reportedTokens"
                summary={value(summary.reported_tokens)}
                rows={rows}
                empty={empty}
              />
              <MonitoringChart
                metric="averageCallDuration"
                summary={
                  summary.average_call_duration === null
                    ? '—'
                    : `${value(summary.average_call_duration)} s`
                }
                rows={rows}
                empty={empty}
              />
              <MonitoringChart
                metric="tokenReportingCoverage"
                summary={
                  summary.token_reporting_coverage === null
                    ? '—'
                    : `${value(summary.token_reporting_coverage * 100)}%`
                }
                detail={
                  summary.token_reporting_denominator === 0
                    ? undefined
                    : t(($) => $['external.monitoring.coverageDetail'], {
                        reported: summary.token_reporting_numerator,
                        total: summary.token_reporting_denominator,
                      })
                }
                rows={rows}
                empty={empty}
              />
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export function ExternalAgentMonitoringPage({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['agentRoster'])
  const profile = useQuery(userProfileQueryOptions())
  const workspace = useAtomValue(currentWorkspaceAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  useDocumentTitle(t(($) => $['external.overview.monitoring']))
  if (!profile.data || workspaceLoading)
    return (
      <ExternalAgentRequestState
        pending={profile.isPending || workspaceLoading}
        error={profile.error}
        retry={() => void profile.refetch()}
        retrying={profile.isFetching}
      />
    )
  const timezone = profile.data.profile.timezone ?? 'UTC'
  return (
    <MonitoringSession
      key={`${workspace.id}:${workspace.role}:${agentId}:${timezone}`}
      agentId={agentId}
      timezone={timezone}
    />
  )
}
