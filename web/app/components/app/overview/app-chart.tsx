'use client'
import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { Dayjs } from 'dayjs'
import type { SelectorParam } from 'i18next'
import type { ReactNode } from 'react'
import type { ChartRow } from './app-chart-utils'
import type { BizChartConfig, ChartResponse } from './chart-queries'
import { Button } from '@langgenius/dify-ui/button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useQueries } from '@tanstack/react-query'
import ReactECharts from 'echarts-for-react/lib/core'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { echarts } from '@/app/components/base/line-chart/echarts'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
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
import {
  CHART_TRANSLATION_SELECTOR_MAP,
  getOverviewChartConfigs,
  getOverviewChartQueryOptions,
} from './chart-queries'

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
  const titleId = React.useId()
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

const Chart: React.FC<IChartProps> = ({
  basicInfo: { title, explanation },
  chartType = 'conversations',
  chartData,
  valueKey,
  isAvg,
  unit = '',
  yMax,
  className,
}) => {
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
    <ChartFrame title={title} explanation={explanation} className={className}>
      <div className="flex h-8 shrink-0 items-baseline gap-1 px-6 py-1">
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
      <div className="h-60 shrink-0 px-6 pb-4">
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
  response,
  pending,
  failed,
  retry,
  period,
  config: {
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
  response: ChartResponse | undefined
  pending: boolean
  failed: boolean
  retry: () => void
  period: PeriodParams
}) {
  const { t } = useTranslation(['appOverview', 'common'])
  const fallbackKey = emptyValueKey ?? valueKey
  const titleSelector: SelectorParam<'appOverview'> = CHART_TRANSLATION_SELECTOR_MAP[titleKey]
  const explanationSelector: SelectorParam<'appOverview'> =
    CHART_TRANSLATION_SELECTOR_MAP[explanationKey]
  const unitSelector: SelectorParam<'appOverview'> | undefined = unitKey
    ? CHART_TRANSLATION_SELECTOR_MAP[unitKey]
    : undefined
  const title = t(titleSelector, { ns: 'appOverview', defaultValue: titleKey })
  const explanation = t(explanationSelector, { ns: 'appOverview', defaultValue: explanationKey })

  if (pending || !response) {
    return (
      <ChartFrame title={title} explanation={explanation} className={className} busy={pending}>
        {!pending && failed ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6">
            <p role="alert" className="system-sm-regular text-text-tertiary">
              {t(($) => $['api.actionFailed'], { ns: 'common' })}
            </p>
            <Button variant="secondary" onClick={retry}>
              {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
            </Button>
          </div>
        ) : (
          <div
            role="status"
            aria-label={t(($) => $.loading, { ns: 'common' })}
            className="flex flex-1 flex-col gap-4 px-6 pt-1 pb-4"
          >
            <SkeletonRectangle className="h-6 w-16" />
            <SkeletonRectangle className="w-full flex-1" />
          </div>
        )}
      </ChartFrame>
    )
  }

  const noDataFlag = !response.data || response.data.length === 0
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
      {...(noDataFlag && { yMax: yMaxWhenEmpty })}
    />
  )
}

export function AppCharts({ id, period, appMode }: AppChartsProps) {
  const configs = getOverviewChartConfigs(appMode)
  const queries = useQueries({
    queries: getOverviewChartQueryOptions(id, appMode, period.query),
  })
  const pending = queries.some((query) => query.isPending)
  const retryFailedQueries = () => {
    queries
      .filter((query) => query.isError && !query.data)
      .forEach((query) => {
        void query.refetch()
      })
  }
  return (
    <div className="grid w-full grid-cols-1 gap-3 xl:grid-cols-2" aria-busy={pending || undefined}>
      {configs.map((config, index) => {
        const query = queries[index]!
        return (
          <ChartCard
            key={config.titleKey}
            config={config}
            response={query.data}
            pending={pending}
            failed={query.isError}
            retry={retryFailedQueries}
            period={period}
          />
        )
      })}
    </div>
  )
}

export default Chart
