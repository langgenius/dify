import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { days, formatCount, formatDay, snapshotDay } from '../trigger-usage-demo/fixtures'
import { totalCount } from './fixtures'
import { UsageShare } from './usage-row'

// Gateway sends only meta.channel. Model a single day of positive CONSUME postings,
// grouped by hour and channel, independently of the live quota counter.
const channels = ['service_api', 'webapp', 'console', 'mcp'] as const
type Channel = (typeof channels)[number]
const colors: Record<Channel, string> = {
  service_api: 'bg-util-colors-blue-blue-500',
  webapp: 'bg-util-colors-teal-teal-500',
  console: 'bg-util-colors-violet-violet-500',
  mcp: 'bg-util-colors-orange-orange-500',
}
const badgeColors: Record<Channel, string> = {
  service_api: 'bg-util-colors-blue-blue-50 text-util-colors-blue-blue-700',
  webapp: 'bg-util-colors-teal-teal-50 text-util-colors-teal-teal-700',
  console: 'bg-util-colors-violet-violet-50 text-util-colors-violet-violet-700',
  mcp: 'bg-util-colors-orange-orange-50 text-util-colors-orange-orange-700',
}
const hours = [
  5, 4, 4, 3, 3, 5, 7, 12, 20, 29, 36, 32, 23, 26, 35, 41, 38, 30, 22, 17, 15, 13, 9, 6,
]
const formatHour = (hour: number) => `${String(hour).padStart(2, '0')}:00`

function postings(day: number) {
  return hours.slice(0, day === snapshotDay ? 18 : 24).map((base, hour) => {
    const n = (day * 3 + hour * 7) % 11
    const counts = {
      service_api: base + n + (day === 16 && hour === 15 ? 186 : 0),
      webapp: Math.floor(base * 0.68) + n,
      console: hour >= 8 && hour < 19 ? n + 3 : 0,
      mcp: Math.floor((base + n) / 6),
    }
    return { hour, counts, count: channels.reduce((sum, key) => sum + counts[key], 0) }
  })
}

export function AppRunsDetails() {
  const { t } = useTranslation(['app', 'appLog', 'appAnnotation', 'billing', 'common'])
  const [day, setDay] = useState(snapshotDay)
  const [hour, setHour] = useState<number>()
  const labels = {
    service_api: 'Service API',
    webapp: t(($) => $['triggerBy.appRun'], { ns: 'appLog' }),
    console: t(($) => $['triggerBy.debugging'], { ns: 'appLog' }),
    mcp: 'MCP',
  }
  const data = postings(day)
  const peak = Math.ceil(Math.max(...data.map((entry) => entry.count)) / 20) * 20
  const selected = data.filter((entry) => hour === undefined || entry.hour === hour)
  const totals = channels
    .map((key) => ({
      key,
      count: selected.reduce((sum, entry) => sum + entry.counts[key], 0),
    }))
    .sort((a, b) => b.count - a.count)
  const total = totalCount(totals)

  return (
    <>
      <section className="rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg px-4 pt-4 pb-3.5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-baseline gap-2 tabular-nums">
            <span className="title-2xl-semi-bold text-text-primary">
              {formatCount(totalCount(data))}
            </span>
            <span className="system-xs-regular text-text-tertiary">
              {formatDay(day)} · 00:00 – {formatHour(data.length)}
            </span>
          </div>
          <span className="inline-flex items-center gap-1 system-xs-regular text-text-tertiary">
            <span aria-hidden className="i-ri-time-line size-3.5 text-text-quaternary" />
            {t(($) => $['usagePage.runPostingTime'], { ns: 'billing' })} · UTC+8
          </span>
        </div>
        <div className="mt-3 grid grid-cols-7 gap-0.5 rounded-[10px] bg-components-segmented-control-bg-normal p-0.5">
          {days.slice(-7).map((date) => (
            <button
              type="button"
              key={date}
              aria-pressed={date === day}
              className="rounded-lg border-[0.5px] border-transparent py-1.5 system-2xs-medium text-text-secondary tabular-nums outline-state-accent-solid transition-[background-color,border-color,color,box-shadow] hover:bg-state-base-hover focus-visible:outline-2 aria-pressed:border-components-segmented-control-item-active-border aria-pressed:bg-components-segmented-control-item-active-bg aria-pressed:text-text-accent-light-mode-only aria-pressed:shadow-xs sm:system-xs-medium"
              onClick={() => {
                setDay(date)
                setHour(undefined)
              }}
            >
              {formatDay(date)}
            </button>
          ))}
        </div>
        <div className="relative ms-9 mt-5 mb-7 flex h-34 items-stretch">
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
                {peak * fraction}
              </span>
            </div>
          ))}
          {data.map((entry) => {
            const isSelected = hour === entry.hour
            const visibleChannels = channels.filter((key) => entry.counts[key] > 0)
            const showTick =
              isSelected ||
              (entry.hour % 4 === 0 && (hour === undefined || Math.abs(entry.hour - hour) > 1))

            return (
              <Tooltip key={entry.hour}>
                <TooltipTrigger
                  aria-label={`${formatHour(entry.hour)} · ${entry.count}`}
                  aria-pressed={isSelected}
                  onClick={() => setHour(isSelected ? undefined : entry.hour)}
                  className={cn(
                    'group relative flex min-w-0 flex-1 items-end justify-center rounded-t-md outline-state-accent-solid transition-colors hover:bg-state-base-hover/60 focus-visible:outline-2',
                    isSelected && 'bg-state-accent-hover/50 hover:bg-state-accent-hover/70',
                  )}
                >
                  <span
                    className={cn(
                      'flex h-full w-2/3 max-w-5 flex-col-reverse gap-px overflow-hidden transition-opacity duration-150',
                      hour !== undefined && !isSelected && 'opacity-30 group-hover:opacity-65',
                    )}
                  >
                    {visibleChannels.map((key) => (
                      <span
                        key={key}
                        className={cn(
                          'w-full transition-[height,filter] duration-200 group-hover:brightness-95 first:rounded-b-[2px] last:rounded-t-[3px]',
                          colors[key],
                        )}
                        style={{ height: `${(entry.counts[key] / peak) * 100}%` }}
                      />
                    ))}
                  </span>
                  {showTick && (
                    <span
                      className={cn(
                        'absolute top-full mt-2 rounded px-1 py-px system-2xs-regular whitespace-nowrap text-text-tertiary tabular-nums transition-colors',
                        isSelected && 'bg-state-accent-hover system-2xs-medium text-text-accent',
                        hour !== undefined && !isSelected && 'opacity-65',
                      )}
                    >
                      {formatHour(entry.hour)}
                    </span>
                  )}
                </TooltipTrigger>
                <TooltipContent>
                  <div className="min-w-40 p-0.5">
                    <div className="mb-1.5 flex items-center justify-between gap-4 border-b border-divider-subtle pb-1.5 system-xs-semibold text-text-primary tabular-nums">
                      <span>
                        {formatHour(entry.hour)} – {formatHour(entry.hour + 1)}
                      </span>
                      <span>{formatCount(entry.count)}</span>
                    </div>
                    <div className="space-y-1">
                      {channels.map((key) => (
                        <div
                          key={key}
                          className="flex items-center gap-1.5 system-xs-regular text-text-secondary tabular-nums"
                        >
                          <span className={cn('size-2 shrink-0 rounded-full', colors[key])} />
                          <span>{labels[key]}</span>
                          <span className="ms-auto system-xs-medium text-text-primary">
                            {formatCount(entry.counts[key])}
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
      </section>
      <div className="pb-5">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="system-sm-semibold text-text-primary">
            {t(($) => $['hitHistoryTable.source'], { ns: 'appAnnotation' })}
          </h3>
          <Badge>{formatCount(total)}</Badge>
          {hour !== undefined && (
            <button
              type="button"
              className="ms-auto inline-flex items-center gap-1 rounded-md border border-divider-accent bg-state-accent-hover px-2 py-0.5 system-xs-medium text-text-accent outline-state-accent-solid transition-colors hover:bg-state-accent-hover-alt focus-visible:outline-2"
              onClick={() => setHour(undefined)}
            >
              <span aria-hidden className="i-ri-time-line size-3 opacity-80" />
              <span>
                {formatHour(hour)} – {formatHour(hour + 1)}
              </span>
              <span aria-hidden className="i-ri-close-line size-3.5 opacity-75" />
              <span className="sr-only">{t(($) => $['operation.clear'], { ns: 'common' })}</span>
            </button>
          )}
        </div>
        <div className="mt-2.5 grid h-8 grid-cols-[minmax(0,1fr)_38%_3.75rem] items-center gap-3 rounded-lg bg-background-section-burn px-2.5 system-2xs-medium-uppercase tracking-wide text-text-tertiary">
          <span>{t(($) => $['hitHistoryTable.source'], { ns: 'appAnnotation' })}</span>
          <span className="text-end">%</span>
          <span className="text-end">
            {t(($) => $['marketplace.template.usageCount'], { ns: 'app' })}
          </span>
        </div>
        <div className="mt-1">
          {totals.map(({ key, count }) => (
            <div key={key} className="border-b border-divider-subtle py-0.5 last:border-b-0">
              <div className="grid min-h-11 grid-cols-[minmax(0,1fr)_38%_3.75rem] items-center gap-3 rounded-lg px-2.5 py-2 tabular-nums transition-colors hover:bg-state-base-hover/60">
                <span
                  className={cn(
                    'inline-flex w-fit items-center gap-1.5 rounded-md px-2 py-0.5 system-xs-medium whitespace-nowrap',
                    badgeColors[key],
                  )}
                >
                  <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', colors[key])} />
                  {labels[key]}
                </span>
                <UsageShare count={count} total={total} color={colors[key]} />
                <span className="text-end system-sm-semibold text-text-primary">
                  {formatCount(count)}
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </>
  )
}
