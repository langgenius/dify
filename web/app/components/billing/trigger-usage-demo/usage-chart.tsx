import type { Source } from './fixtures'
import { cn } from '@langgenius/dify-ui/cn'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { apps, formatCount, formatDay, snapshotDay, sourceColors, sources, usage } from './fixtures'
import { useSourceLabels } from './use-source-labels'

type ChartProps = {
  dates: number[]
  source?: Source
  day?: number
  onDay: (day?: number) => void
  onSource: (source?: Source) => void
  onRange: (range: number) => void
}

export function UsageChart({ dates, source, day, onDay, onSource, onRange }: ChartProps) {
  const { t } = useTranslation(['appLog'])
  const labels = useSourceLabels()
  const totals = sources.map((kind) => ({
    kind,
    apps: apps.filter((app) => app.source === kind),
  }))
  const columns = dates.map((date) => {
    const segments = totals
      .filter(({ kind }) => !source || source === kind)
      .map(({ kind, apps }) => ({
        kind,
        value: apps.reduce((sum, app) => sum + (app.daily[date - 1] ?? 0), 0),
      }))
    return { date, segments, value: segments.reduce((sum, segment) => sum + segment.value, 0) }
  })
  const peak = Math.max(...columns.map((column) => column.value), 1)
  const unit = peak > 1000 ? 500 : 100
  const scale = Math.ceil(peak / unit) * unit
  return (
    <section className="rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg px-4 pt-4 pb-3.5 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex items-baseline gap-2">
          <span className="title-2xl-semi-bold text-text-primary tabular-nums">
            {formatCount(columns.reduce((sum, column) => sum + column.value, 0))}
          </span>
          <span className="system-xs-regular text-text-tertiary tabular-nums">
            {formatDay(snapshotDay - dates.length + 1)} – {formatDay(snapshotDay)}
          </span>
        </div>
        <SegmentedControl<number>
          aria-label={t(($) => $['export.timeRange'], { ns: 'appLog' })}
          className="max-sm:w-full"
          value={dates.length}
          onValueChange={onRange}
        >
          <SegmentedControlItem<number> value={7} className="max-sm:flex-1">
            {t(($) => $['filter.period.last7days'], { ns: 'appLog' })}
          </SegmentedControlItem>
          <SegmentedControlItem<number> value={snapshotDay} className="max-sm:flex-1">
            {t(($) => $['filter.period.monthToDate'], { ns: 'appLog' })}
          </SegmentedControlItem>
        </SegmentedControl>
      </div>

      <div className="relative ms-10 mt-5 mb-7 h-34">
        {[0, 0.5, 1].map((fraction) => (
          <div
            key={fraction}
            aria-hidden
            className={cn(
              'pointer-events-none absolute inset-x-0 border-t border-divider-regular',
              fraction > 0 && 'border-dashed',
            )}
            style={{ bottom: `${fraction * 100}%` }}
          >
            <span className="absolute end-full me-2.5 -translate-y-1/2 system-2xs-regular text-text-tertiary tabular-nums">
              {formatCount(scale * fraction)}
            </span>
          </div>
        ))}
        <div className="relative flex h-full items-stretch">
          {columns.map(({ date, value, segments }, index) => {
            const isSelected = day === date
            const visibleSegments = segments.filter((segment) => segment.value > 0)
            const hideTick =
              dates.length > 7 &&
              !isSelected &&
              (index % 3 !== 0 || (day !== undefined && Math.abs(date - day) === 1))

            return (
              <Tooltip key={date}>
                <TooltipTrigger
                  aria-label={`${formatDay(date)} · ${formatCount(value)}`}
                  aria-pressed={isSelected}
                  className={cn(
                    'group relative flex min-w-0 flex-1 items-end justify-center rounded-t-md outline-state-accent-solid transition-colors hover:bg-state-base-hover/60 focus-visible:outline-2',
                    isSelected && 'bg-state-accent-hover/50 hover:bg-state-accent-hover/70',
                  )}
                  onClick={() => onDay(isSelected ? undefined : date)}
                >
                  <span
                    className={cn(
                      'flex h-full flex-col-reverse gap-px overflow-hidden transition-opacity duration-150',
                      dates.length > 7 ? 'w-3/5 max-w-5' : 'w-1/2 max-w-8',
                      day && !isSelected && 'opacity-30 group-hover:opacity-65',
                    )}
                  >
                    {visibleSegments.map(({ kind, value: segmentValue }) => (
                      <span
                        key={kind}
                        className={cn(
                          'w-full transition-[height,filter] duration-200 group-hover:brightness-95 first:rounded-b-[2px] last:rounded-t-[4px]',
                          sourceColors[kind],
                        )}
                        style={{ height: `${(segmentValue / scale) * 100}%` }}
                      />
                    ))}
                  </span>
                  <span
                    className={cn(
                      'absolute top-full mt-2 rounded px-1 py-px system-2xs-regular whitespace-nowrap text-text-tertiary tabular-nums transition-colors',
                      isSelected && 'bg-state-accent-hover system-2xs-medium text-text-accent',
                      day && !isSelected && 'opacity-65',
                      hideTick && 'hidden',
                    )}
                  >
                    {dates.length > 7 ? date : formatDay(date)}
                  </span>
                </TooltipTrigger>
                <TooltipContent>
                  <div className="min-w-36 p-0.5">
                    <div className="mb-1.5 flex items-center justify-between gap-4 border-b border-divider-subtle pb-1.5 system-xs-semibold text-text-primary tabular-nums">
                      <span>{formatDay(date)}</span>
                      <span>{formatCount(value)}</span>
                    </div>
                    <div className="space-y-1">
                      {segments.map(({ kind, value: segmentValue }) => (
                        <div
                          key={kind}
                          className="flex items-center gap-1.5 system-xs-regular text-text-secondary tabular-nums"
                        >
                          <span
                            className={cn('size-2 shrink-0 rounded-full', sourceColors[kind])}
                          />
                          <span>{labels[kind]}</span>
                          <span className="ms-auto system-xs-medium text-text-primary">
                            {formatCount(segmentValue)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </TooltipContent>
              </Tooltip>
            )
          })}
        </div>
      </div>

      <div className="mt-1 grid grid-cols-3 gap-1.5 border-t border-divider-subtle pt-3 sm:flex sm:flex-wrap sm:items-center sm:justify-center sm:gap-2">
        {totals.map(({ kind, apps: sourceApps }) => (
          <button
            key={kind}
            type="button"
            aria-pressed={kind === source}
            onClick={() => onSource(source === kind ? undefined : kind)}
            className={cn(
              'flex flex-col items-center justify-center gap-0.5 rounded-lg border px-2 py-1.5 outline-state-accent-solid transition-colors focus-visible:outline-2 sm:flex-row sm:gap-1.5 sm:px-2.5 sm:py-1',
              kind === source
                ? 'border-components-actionbar-border-accent bg-state-accent-hover shadow-2xs'
                : 'border-divider-subtle bg-background-section/60 hover:border-divider-regular hover:bg-state-base-hover',
              source && source !== kind && 'opacity-45 hover:opacity-80',
            )}
          >
            <span className="inline-flex items-center gap-1.5 system-xs-regular text-text-secondary">
              <span className={cn('size-2 shrink-0 rounded-full', sourceColors[kind])} />
              <span>{labels[kind]}</span>
            </span>
            <span className="system-xs-semibold text-text-primary tabular-nums">
              {formatCount(sourceApps.reduce((sum, app) => sum + usage(app, dates), 0))}
            </span>
          </button>
        ))}
      </div>
    </section>
  )
}
