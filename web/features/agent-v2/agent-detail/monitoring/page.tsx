'use client'

import type { ReactNode } from 'react'
import type { AgentMonitoringMetric } from './metrics'
import type { AgentMonitoringPeriod } from './time-range-picker'
import { Button } from '@langgenius/dify-ui/button'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import dayjs from 'dayjs'
import { Suspense, useDeferredValue, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Chip from '@/app/components/base/chip'
import ErrorBoundary from '@/app/components/base/error-boundary'
import { consoleQuery } from '@/service/console'
import { AgentDetailSectionSurface } from '../section-surface'
import { AgentMonitoringChart } from './chart'
import { getAgentMonitoringMetrics } from './metrics'
import { AgentMonitoringTimeRangePicker } from './time-range-picker'
import { AgentTracingConfiguration } from './tracing-configuration'

type SourceFilterValue = string
type SourceFilterItem = {
  value: SourceFilterValue
  name: string
}
type AgentMonitoringPageProps = {
  agentId: string
}

const queryDateFormat = 'YYYY-MM-DD HH:mm'

const getDefaultPeriodQuery = () => {
  const start = dayjs().startOf('day')
  const end = dayjs().endOf('day')

  return {
    start: start.format(queryDateFormat),
    end: end.format(queryDateFormat),
  }
}

export function AgentMonitoringPage({ agentId }: AgentMonitoringPageProps) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const [period, setPeriod] = useState<AgentMonitoringPeriod>(() => ({
    name: t(($) => $['agentDetail.monitoring.timeRanges.today']),
    query: getDefaultPeriodQuery(),
  }))
  const [sourceFilter, setSourceFilter] = useState<SourceFilterValue>('all')
  const queryClient = useQueryClient()
  const logSourcesQuery = useQuery(
    consoleQuery.agent.byAgentId.logSources.get.queryOptions({
      input: {
        params: {
          agent_id: agentId,
        },
      },
    }),
  )
  // Keeps the current charts, with their own dates, while a changed filter loads.
  const shownPeriod = useDeferredValue(period)
  const shownSource = useDeferredValue(sourceFilter)
  const isRefreshing = shownPeriod !== period || shownSource !== sourceFilter
  // Suspense throws a cached failure again. Without it, selecting that filter again asks again.
  const forgetFailedStatistics = () =>
    queryClient.removeQueries({
      queryKey: consoleQuery.agent.byAgentId.statistics.summary.get.key({
        input: { params: { agent_id: agentId } },
        type: 'query',
      }),
      predicate: ({ state }) => state.status === 'error' && state.data === undefined,
    })
  const handlePeriodChange = (nextPeriod: AgentMonitoringPeriod) => {
    forgetFailedStatistics()
    setPeriod(nextPeriod)
  }
  const handleSourceChange = (nextSource: SourceFilterValue) => {
    forgetFailedStatistics()
    setSourceFilter(nextSource)
  }
  const sources = (logSourcesQuery.data?.groups ?? []).flatMap((group) => group.sources ?? [])
  const sourceItems: SourceFilterItem[] = [
    {
      value: 'all' as const,
      name: t(($) => $['agentDetail.monitoring.sources.all']),
    },
    ...sources.map((source) => ({
      value: source.id,
      name: source.app_name,
    })),
  ]

  return (
    <AgentDetailSectionSurface
      label={t(($) => $['agentDetail.sections.monitoring'])}
      busy={isRefreshing}
    >
      <ScrollArea className="min-h-0 flex-1 overflow-hidden">
        <ScrollAreaViewport>
          <ScrollAreaContent className="pb-3">
            <header className="px-6 pt-3 pb-2">
              <div className="min-w-0">
                <h2 className="system-xl-semibold text-text-primary">
                  {t(($) => $['agentDetail.monitoring.title'])}
                </h2>
                <p className="mt-1 system-xs-regular text-text-tertiary">
                  {t(($) => $['agentDetail.monitoring.description'])}
                </p>
              </div>

              <div className="mt-3 flex min-w-0 flex-wrap items-end justify-between gap-3">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <AgentMonitoringTimeRangePicker value={period} onChange={handlePeriodChange} />

                  <Chip<SourceFilterValue>
                    showLeftIcon={false}
                    value={sourceFilter}
                    items={sourceItems}
                    label={t(($) => $['agentDetail.metadata.sourceLabel'])}
                    onSelect={(item) => handleSourceChange(item.value)}
                    onClear={() => handleSourceChange('all')}
                  />
                </div>
                <AgentTracingConfiguration agentId={agentId} />
              </div>
            </header>
            <div className="px-6 pt-2">
              <ErrorBoundary
                key={agentId}
                onError={forgetFailedStatistics}
                resetKeys={[shownPeriod.query.start, shownPeriod.query.end, shownSource]}
                fallback={(_, retry) => (
                  <AgentMonitoringState>
                    <div className="flex items-center justify-center gap-2">
                      <span role="alert">{t(($) => $['agentDetail.monitoring.loadFailed'])}</span>
                      <Button variant="secondary" size="sm" onClick={retry}>
                        {tCommon(($) => $['operation.retry'])}
                      </Button>
                    </div>
                  </AgentMonitoringState>
                )}
              >
                <Suspense
                  fallback={
                    <div role="status" aria-label={tCommon(($) => $.loading)}>
                      <AgentMonitoringCharts metrics={getAgentMonitoringMetrics()} isLoading />
                    </div>
                  }
                >
                  <AgentMonitoringStatistics
                    agentId={agentId}
                    period={shownPeriod}
                    source={shownSource}
                  />
                </Suspense>
              </ErrorBoundary>
            </div>
          </ScrollAreaContent>
        </ScrollAreaViewport>
        <ScrollAreaScrollbar>
          <ScrollAreaThumb />
        </ScrollAreaScrollbar>
      </ScrollArea>
    </AgentDetailSectionSurface>
  )
}

function AgentMonitoringStatistics({
  agentId,
  period,
  source,
}: {
  agentId: string
  period: AgentMonitoringPeriod
  source: SourceFilterValue
}) {
  const { data } = useSuspenseQuery(
    consoleQuery.agent.byAgentId.statistics.summary.get.queryOptions({
      input: {
        params: {
          agent_id: agentId,
        },
        query: {
          ...period.query,
          ...(source !== 'all' ? { source } : {}),
        },
      },
    }),
  )

  return <AgentMonitoringCharts metrics={getAgentMonitoringMetrics(data, period.query)} />
}

function AgentMonitoringCharts({
  isLoading,
  metrics,
}: {
  isLoading?: boolean
  metrics: AgentMonitoringMetric[]
}) {
  return (
    <div className="grid w-full grid-cols-1 gap-3 xl:grid-cols-2">
      {metrics.map((metric) => (
        <AgentMonitoringChart
          key={metric.id}
          isLoading={isLoading}
          titleKey={metric.titleKey}
          explanationKey={metric.explanationKey}
          summaryValue={metric.summaryValue}
          rows={metric.rows}
          chartType={metric.chartType}
          valueKey={metric.valueKey}
          unitKey={metric.unitKey}
          yMaxWhenEmpty={metric.yMaxWhenEmpty}
        />
      ))}
    </div>
  )
}

function AgentMonitoringState({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-79 items-center justify-center rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg px-6 py-8 text-center system-sm-regular text-text-tertiary">
      {children}
    </div>
  )
}
