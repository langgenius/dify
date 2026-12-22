import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDay, snapshotDay } from '../trigger-usage-demo/fixtures'
import { storage } from './fixtures'

const samples = storage.map((point, index) => {
  const [hour = 0, minute = 0] = point.time.split(':').map(Number)
  const previous = storage[index - 1]
  const delta = previous && point.mb - previous.mb
  return {
    ...point,
    at: `${formatDay(point.day)} ${point.time}`,
    minute: point.day * 1440 + hour * 60 + minute,
    delta: delta === undefined ? '—' : `${delta > 0 ? '+' : ''}${delta}`,
  }
})

function DeltaPill({ delta }: { delta: string }) {
  if (delta === '—') return <span className="text-text-quaternary">—</span>
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-md px-1.5 py-0.5 system-2xs-medium tabular-nums',
        delta.startsWith('-')
          ? 'bg-components-badge-bg-green-soft text-text-success'
          : 'bg-components-badge-bg-gray-soft text-text-secondary',
      )}
    >
      {delta}
    </span>
  )
}

export function StorageDetails() {
  const { t } = useTranslation(['appLog', 'billing'])
  const [range, setRange] = useState(7)
  const [selected, setSelected] = useState<string>()
  const gradientId = useId()
  const data = samples.filter((sample) => sample.day > snapshotDay - range)
  const first = data[0]
  const last = data[data.length - 1]
  if (!first || !last) return null
  const active = data.find((sample) => sample.at === selected) ?? last
  const min = Math.floor(Math.min(...data.map((s) => s.mb)) / 50) * 50
  const max = Math.max(min + 50, Math.ceil(Math.max(...data.map((s) => s.mb)) / 50) * 50)
  const points = data.map((sample) => ({
    ...sample,
    x: ((sample.minute - first.minute) / Math.max(last.minute - first.minute, 1)) * 100,
    y: ((max - sample.mb) / (max - min)) * 100,
  }))
  const activePoint = points.find((point) => point.at === active.at) ?? points[points.length - 1]
  const line = points.map(({ x, y }) => `${x},${y}`).join(' ')
  const midDay = Math.round((first.day + last.day) / 2)

  return (
    <>
      <section className="rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg px-4 pt-4 pb-3.5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-2 tabular-nums">
            <span className="title-2xl-semi-bold text-text-primary">{active.mb} MB</span>
            <span className="system-xs-regular text-text-tertiary">{active.at}</span>
            {active.delta !== '—' && <DeltaPill delta={`${active.delta} MB`} />}
          </div>
          <SegmentedControl<number>
            aria-label={t(($) => $['filter.timeRange'], { ns: 'appLog' })}
            className="max-sm:w-full"
            value={range}
            onValueChange={(value) => {
              setRange(value)
              setSelected(undefined)
            }}
          >
            <SegmentedControlItem<number> value={7} className="max-sm:flex-1">
              {t(($) => $['filter.period.last7days'], { ns: 'appLog' })}
            </SegmentedControlItem>
            <SegmentedControlItem<number> value={snapshotDay} className="max-sm:flex-1">
              {t(($) => $['filter.period.monthToDate'], { ns: 'appLog' })}
            </SegmentedControlItem>
          </SegmentedControl>
        </div>
        <div className="relative ms-10 me-3 mt-5 h-34 text-text-accent">
          {[min, (min + max) / 2, max].map((value) => (
            <div
              key={value}
              aria-hidden
              className={cn(
                'pointer-events-none absolute inset-x-0 border-t border-divider-regular',
                value > min && 'border-dashed',
              )}
              style={{ bottom: `${((value - min) / (max - min)) * 100}%` }}
            >
              <span className="absolute end-full me-2.5 -translate-y-1/2 system-2xs-regular text-text-tertiary tabular-nums">
                {value}
              </span>
            </div>
          ))}
          {activePoint && (
            <div
              aria-hidden
              className="pointer-events-none absolute bottom-0 border-s border-dashed border-divider-accent"
              style={{ left: `${activePoint.x}%`, top: `${activePoint.y}%` }}
            />
          )}
          <svg
            aria-hidden
            className="absolute inset-0 size-full overflow-visible"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
          >
            <defs>
              <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="currentColor" stopOpacity=".18" />
                <stop offset="100%" stopColor="currentColor" stopOpacity=".01" />
              </linearGradient>
            </defs>
            <polygon points={`0,100 ${line} 100,100`} fill={`url(#${gradientId})`} />
            <polyline
              points={line}
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              fill="none"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          {points.map(({ at, mb, delta, x, y }) => (
            <Tooltip key={at}>
              <TooltipTrigger
                aria-label={`${at} · ${mb} MB`}
                aria-pressed={at === active.at}
                onClick={() => setSelected(at)}
                style={{ left: `${x}%`, top: `${y}%` }}
                className="group absolute flex size-6 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full outline-state-accent-solid focus-visible:outline-2"
              >
                <span className="size-2 rounded-full border-2 border-current bg-components-panel-bg transition-transform group-hover:scale-125 group-aria-pressed:size-2.5 group-aria-pressed:bg-current group-aria-pressed:ring-4 group-aria-pressed:ring-current/15" />
              </TooltipTrigger>
              <TooltipContent>
                <div className="min-w-32 p-0.5 tabular-nums">
                  <div className="system-2xs-regular text-text-tertiary">{at}</div>
                  <div className="mt-1 flex items-center justify-between gap-3">
                    <span className="system-xs-semibold text-text-primary">{mb} MB</span>
                    <DeltaPill delta={delta === '—' ? '—' : `${delta} MB`} />
                  </div>
                </div>
              </TooltipContent>
            </Tooltip>
          ))}
        </div>
        <div className="ms-10 me-3 mt-2.5 flex justify-between system-2xs-regular text-text-tertiary tabular-nums">
          <span>{formatDay(first.day)}</span>
          {midDay > first.day && midDay < last.day && <span>{formatDay(midDay)}</span>}
          <span>{formatDay(last.day)}</span>
        </div>
      </section>
      <div className="pb-5">
        <div className="flex items-center gap-2">
          <h3 className="system-sm-semibold text-text-primary">
            {t(($) => $['usagePage.storageSnapshots'], { ns: 'billing' })}
          </h3>
          <Badge>{data.length}</Badge>
        </div>
        <div className="mt-2.5 grid h-8 grid-cols-[minmax(0,1fr)_25%_25%] items-center rounded-lg bg-background-section-burn px-2.5 text-end system-2xs-medium-uppercase tracking-wide text-text-tertiary">
          <span className="text-start">{t(($) => $['detail.time'], { ns: 'appLog' })} · UTC+8</span>
          <span>MB</span>
          <span>Δ MB</span>
        </div>
        <div className="mt-1">
          {[...data].reverse().map(({ at, mb, delta }) => {
            const isActive = at === active.at
            return (
              <div key={at} className="border-b border-divider-subtle py-0.5 last:border-b-0">
                <button
                  type="button"
                  aria-pressed={isActive}
                  onClick={() => setSelected(at)}
                  className="grid min-h-10.5 w-full grid-cols-[minmax(0,1fr)_25%_25%] items-center rounded-lg px-2.5 py-2 text-end system-xs-regular text-text-secondary tabular-nums outline-state-accent-solid transition-colors hover:bg-state-base-hover focus-visible:outline-2 aria-pressed:bg-state-accent-hover"
                >
                  <span className="inline-flex items-center gap-2 text-start">
                    <span
                      aria-hidden
                      className={cn(
                        'size-1.5 shrink-0 rounded-full transition-colors',
                        isActive ? 'bg-state-accent-solid' : 'bg-divider-deep',
                      )}
                    />
                    <span className={cn(isActive && 'system-xs-medium text-text-accent')}>
                      {at}
                    </span>
                  </span>
                  <span className="system-sm-semibold text-text-primary">{mb}</span>
                  <span className="justify-self-end">
                    <DeltaPill delta={delta} />
                  </span>
                </button>
              </div>
            )
          })}
        </div>
      </div>
    </>
  )
}
