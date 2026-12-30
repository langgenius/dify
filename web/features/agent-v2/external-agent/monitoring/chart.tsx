import type { EChartsOption, LineSeriesOption } from 'echarts'
import type { MonitoringMetric, MonitoringRow } from './data'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import dayjs from 'dayjs'
import ReactECharts from 'echarts-for-react/lib/core'
import { useCallback, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { echarts } from '@/app/components/base/line-chart/echarts'
import { formatToLocalTime } from '@/utils/format'

const hintKeys = {
  calls: 'external.monitoring.callsHint',
  reportedTokens: 'external.monitoring.reportedTokensHint',
  averageCallDuration: 'external.monitoring.averageCallDurationHint',
  tokenReportingCoverage: 'external.monitoring.tokenReportingCoverageHint',
} as const

const minimumMax: Record<MonitoringMetric, number> = {
  calls: 8,
  reportedTokens: 4000,
  averageCallDuration: 20,
  tokenReportingCoverage: 100,
}

export function MonitoringChart({
  metric,
  summary,
  detail,
  rows,
  empty,
}: {
  metric: MonitoringMetric
  summary: string
  detail?: string
  rows: MonitoringRow[]
  empty: boolean
}) {
  const { t } = useTranslation(['agentRoster', 'agentV2'])
  const locale = useLocale()
  const titleId = useId()
  const title = t(($) => $[`external.monitoring.${metric}`])
  const numberFormat = useMemo(
    () => new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }),
    [locale],
  )
  const formatValue = useCallback(
    (value: number) => {
      const formatted = numberFormat.format(value)
      if (metric === 'tokenReportingCoverage') return `${formatted}%`
      if (metric === 'averageCallDuration') return `${formatted} s`
      return formatted
    },
    [metric, numberFormat],
  )
  // CSS theme tokens are resolved by the SVG renderer.
  const options = useMemo<EChartsOption>(() => {
    const yMax = Math.max(minimumMax[metric], ...rows.map((row) => row[metric] ?? 0))
    return {
      animation: false,
      grid: {
        top: 28,
        right: 12,
        bottom: 24,
        left: 0,
        outerBoundsMode: 'same',
        outerBoundsContain: 'axisLabel',
      },
      tooltip: {
        trigger: 'axis',
        confine: true,
        valueFormatter: (value) =>
          value === null || value === undefined ? '—' : formatValue(Number(value)),
      },
      xAxis: {
        type: 'category',
        boundaryGap: false,
        data: rows.map((row) => formatToLocalTime(dayjs(row.date), locale, 'MMM D')),
        axisLabel: {
          color: 'var(--color-text-quaternary)',
          fontSize: 12,
          hideOverlap: true,
          alignMinLabel: 'left',
          alignMaxLabel: 'right',
        },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: yMax,
        interval: yMax / 4,
        axisLabel: {
          color: 'var(--color-text-quaternary)',
          fontSize: 12,
          formatter: (value: number) => formatValue(value),
        },
        splitLine: {
          lineStyle: {
            type: 'dashed',
            color: 'var(--color-divider-subtle)',
          },
        },
      },
      series: [
        {
          name: title,
          type: 'line',
          data: rows.map((row) => row[metric]),
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { color: 'var(--color-components-chart-line)', width: 2 },
          itemStyle: {
            color: 'var(--color-components-chart-line)',
            borderColor: 'var(--color-components-chart-bg)',
            borderWidth: 1.5,
          },
          areaStyle: {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: 'var(--color-components-chart-area-1)' },
                { offset: 1, color: 'var(--color-components-chart-area-2)' },
              ],
            },
          },
        } satisfies LineSeriesOption,
      ],
    }
  }, [formatValue, locale, metric, rows, title])

  return (
    <article
      aria-labelledby={titleId}
      className="min-w-0 overflow-hidden rounded-xl bg-components-chart-bg shadow-xs"
    >
      <div className="flex items-center gap-1 px-6 pt-6 pb-1">
        <h2 id={titleId} className="system-sm-semibold-uppercase text-text-secondary">
          {title}
        </h2>
        <Infotip>
          <InfotipTrigger aria-labelledby={titleId} />
          <InfotipContent aria-labelledby={titleId}>{t(($) => $[hintKeys[metric]])}</InfotipContent>
        </Infotip>
      </div>
      <div className="flex flex-wrap items-baseline gap-1.5 px-6 py-1">
        <span className="text-xl leading-6 font-semibold text-text-primary">{summary}</span>
        {detail && <span className="system-sm-medium text-text-tertiary">{detail}</span>}
      </div>
      <div className="h-60 px-6 pb-4">
        {empty ? (
          <div className="flex h-full items-center justify-center system-xs-regular text-text-tertiary">
            {t(($) => $['external.monitoring.noCalls'])}
          </div>
        ) : (
          <ReactECharts
            aria-hidden="true"
            echarts={echarts}
            option={options}
            opts={{ renderer: 'svg' }}
            style={{ height: '100%', width: '100%' }}
          />
        )}
      </div>
      {!empty && (
        <table aria-labelledby={titleId} className="sr-only">
          <thead>
            <tr>
              <th scope="col">
                {t(($) => $['agentDetail.monitoring.table.date'], { ns: 'agentV2' })}
              </th>
              <th scope="col">{title}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.date}>
                <th scope="row">
                  <time dateTime={row.date}>
                    {formatToLocalTime(dayjs(row.date), locale, 'MMM D, YYYY')}
                  </time>
                </th>
                <td>{row[metric] === null ? '—' : formatValue(row[metric])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </article>
  )
}
