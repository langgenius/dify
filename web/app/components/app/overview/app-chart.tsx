import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryKey } from '@tanstack/react-query'
import type { Dayjs } from 'dayjs'
import type { SelectorParam } from 'i18next'
import type { ReactNode } from 'react'
import type { ChartRow } from './app-chart-utils'
import type { BizChartConfig, ChartResponse } from './chart-queries'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import dayjs from 'dayjs'
import ReactECharts from 'echarts-for-react/lib/core'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { echarts } from '@/app/components/base/line-chart/echarts'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import {
  buildChartOptions,
  CHART_TYPE_CONFIG,
  getChartValueField,
  getDefaultChartData,
  getDefaultPeriod,
  getSummaryValue,
  getTokenSummary,
  hasNonZeroChartData,
} from './app-chart-utils'
import { CHART_TRANSLATION_SELECTOR_MAP, getOverviewChartConfigs } from './chart-queries'

export type PeriodParams = {
  name: string
  query?: {
    start: string
    end: string
  }
}

export type TimeRange = {
  start: Dayjs
  end: Dayjs
}

export type PeriodParamsWithTimeRange = {
  name: string
  query?: TimeRange
}

type AppChartsProps = {
  appMode: AppDetailWithSite['mode']
  period: PeriodParams
  id: string
}

type IChartProps = {
  className?: string
  busy?: boolean
  basicInfo: { title: string; explanation: string; timePeriod: string }
  valueKey?: string
  isAvg?: boolean
  unit?: string
  yMax?: number
  chartType: keyof typeof CHART_TYPE_CONFIG
  chartData: { data: ChartRow[] }
}

function ChartFrame({
  title,
  explanation,
  className,
  busy,
  children,
}: {
  title: string
  explanation: string
  className?: string
  busy?: boolean
  children: ReactNode
}) {
  const titleId = useId()
  return (
    <section
      aria-labelledby={titleId}
      aria-busy={busy || undefined}
      className={`flex h-79 w-full min-w-0 flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg xl:min-w-120 ${className ?? ''}`}
    >
      <div className="flex h-11 shrink-0 items-center px-6 pt-6 pb-1">
        <div className="flex min-w-0 items-center">
          <div
            id={titleId}
            className="min-w-0 truncate system-sm-semibold-uppercase text-text-secondary"
            title={title}
          >
            {title}
          </div>
          {explanation && (
            <Infotip>
              <InfotipTrigger aria-labelledby={titleId} className="ms-1" />
              <InfotipContent aria-labelledby={titleId} className="w-60">
                {explanation}
              </InfotipContent>
            </Infotip>
          )}
        </div>
      </div>
      {children}
    </section>
  )
}

const ECHARTS_RENDER_OPTIONS = { renderer: 'svg' as const }

const Chart = ({
  basicInfo: { title, explanation },
  chartType = 'conversations',
  chartData,
  valueKey,
  isAvg,
  unit = '',
  yMax,
  className,
  busy,
}: IChartProps) => {
  const { t } = useTranslation(['appOverview'])
  const statistics = chartData.data
  const yField = getChartValueField(statistics, valueKey)
  const options = buildChartOptions({
    statistics,
    chartType,
    yField,
    yMax,
  })
  const summaryValue = getSummaryValue({
    chartType,
    statistics,
    yField,
    isAvg,
    unit,
  })
  const tokenSummary = getTokenSummary(statistics)
  const showTokenSummary =
    CHART_TYPE_CONFIG[chartType].showTokens && hasNonZeroChartData(statistics, 'total_price')
  const isZeroSummary = !hasNonZeroChartData(statistics, yField)

  return (
    <ChartFrame title={title} explanation={explanation} className={className} busy={busy}>
      <div
        className={cn(
          'flex h-8 shrink-0 items-baseline gap-1 px-6 py-1',
          busy && 'opacity-60 transition-opacity',
        )}
      >
        <div
          className={`shrink-0 title-3xl-semi-bold ${isZeroSummary ? 'text-text-quaternary' : 'text-text-primary'}`}
        >
          {summaryValue}
        </div>
        {showTokenSummary && (
          <div className="min-w-0 truncate system-sm-medium text-text-tertiary">
            {t(($) => $['analysis.tokenUsage.consumed'], { ns: 'appOverview' })} Tokens{' '}
            <span>(</span>
            <span className="text-orange-400">~{tokenSummary}</span>
            <span>)</span>
          </div>
        )}
      </div>
      <div className={cn('h-60 shrink-0 px-6 pb-4', busy && 'opacity-60 transition-opacity')}>
        <ReactECharts
          echarts={echarts}
          option={options}
          opts={ECHARTS_RENDER_OPTIONS}
          style={{ height: '100%', width: '100%' }}
        />
      </div>
    </ChartFrame>
  )
}

function ChartCard({
  appId,
  statisticsKey,
  statisticsQuery,
  retry,
  period,
  config: {
    queryOptions,
    chartType,
    titleKey,
    explanationKey,
    valueKey,
    emptyValueKey,
    yMaxWhenEmpty,
    isAvg,
    unitKey,
    className,
  },
}: {
  config: BizChartConfig<ChartResponse>
  appId: string
  /** Matches the statistics of this app only. */
  statisticsKey: QueryKey
  statisticsQuery?: PeriodParams['query']
  retry: () => void
  period: PeriodParams
}) {
  const { t } = useTranslation(['appOverview', 'common'])
  const {
    data: response,
    isError,
    isPending,
    isPlaceholderData,
  } = useQuery({
    ...queryOptions(appId, statisticsQuery),
    placeholderData: keepPreviousDataForKey(statisticsKey),
  })
  const fallbackKey = emptyValueKey ?? valueKey
  const titleSelector: SelectorParam<'appOverview'> = CHART_TRANSLATION_SELECTOR_MAP[titleKey]
  const explanationSelector: SelectorParam<'appOverview'> =
    CHART_TRANSLATION_SELECTOR_MAP[explanationKey]
  const unitSelector: SelectorParam<'appOverview'> | undefined = unitKey
    ? CHART_TRANSLATION_SELECTOR_MAP[unitKey]
    : undefined
  const title = t(titleSelector, { ns: 'appOverview', defaultValue: titleKey })
  const explanation = t(explanationSelector, { ns: 'appOverview', defaultValue: explanationKey })

  const noDataFlag = !response?.data?.length

  // An empty previous time range would draw zeros for the one that is loading.
  if (!response || (isPlaceholderData && noDataFlag)) {
    return (
      <ChartFrame
        title={title}
        explanation={explanation}
        className={className}
        busy={isPending || isPlaceholderData}
      >
        {isError ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6">
            <p role="alert" className="system-sm-regular text-text-tertiary">
              {t(($) => $['api.actionFailed'], { ns: 'common' })}
            </p>
            <Button variant="secondary" onClick={retry}>
              {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
            </Button>
          </div>
        ) : (
          <>
            <div className="flex h-8 shrink-0 items-center px-6 py-1">
              <SkeletonText className="w-16 title-3xl-semi-bold" />
            </div>
            <div className="h-60 shrink-0 px-6 pb-4">
              <Skeleton className="size-full" />
            </div>
          </>
        )}
      </ChartFrame>
    )
  }

  const fallbackData = {
    data: getDefaultChartData({
      ...(period.query ?? getDefaultPeriod()),
      ...(fallbackKey ? { key: fallbackKey } : {}),
    }),
  }

  return (
    <Chart
      basicInfo={{
        title,
        explanation,
        timePeriod: period.name,
      }}
      chartData={noDataFlag ? fallbackData : response}
      chartType={chartType}
      valueKey={valueKey}
      isAvg={isAvg}
      unit={
        unitKey && unitSelector
          ? t(unitSelector, { ns: 'appOverview', defaultValue: unitKey })
          : undefined
      }
      className={className}
      busy={isPlaceholderData}
      {...(noDataFlag && { yMax: yMaxWhenEmpty })}
    />
  )
}

export function AppCharts({ id, period, appMode }: AppChartsProps) {
  const configs = getOverviewChartConfigs(appMode)
  const queryClient = useQueryClient()
  const { statistics } =
    appMode === 'workflow' ? consoleQuery.apps.byAppId.workflow : consoleQuery.apps.byAppId
  const statisticsKey = statistics.key({ input: { params: { app_id: id } }, type: 'query' })
  // The statistics API treats `end` as exclusive, so request through the end of the selected date.
  const statisticsQuery = period.query && {
    start: period.query.start,
    end: dayjs(period.query.end).add(1, 'day').startOf('day').format('YYYY-MM-DD HH:mm'),
  }
  const retryFailedQueries = () => {
    void queryClient.refetchQueries({
      queryKey: statisticsKey,
      type: 'active',
      predicate: ({ state }) => state.status === 'error' && state.data === undefined,
    })
  }
  return (
    <div className="grid w-full grid-cols-1 gap-3 xl:grid-cols-2">
      {configs.map((config) => (
        <ChartCard
          key={config.titleKey}
          config={config}
          appId={id}
          statisticsKey={statisticsKey}
          statisticsQuery={statisticsQuery}
          retry={retryFailedQueries}
          period={period}
        />
      ))}
    </div>
  )
}

export default Chart
