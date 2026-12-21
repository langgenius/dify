import type { DemoApp, Source } from './fixtures'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ResourceName, UsageShare } from '../usage-demo/usage-row'
import {
  apps,
  formatCount,
  formatDay,
  getPage,
  sourceBadgeColors,
  sourceColors,
  usage,
} from './fixtures'
import { useSourceLabels } from './use-source-labels'

function SourceTag({ source, label }: { source: Source; label: string }) {
  return (
    <span
      className={cn(
        'inline-flex w-fit items-center gap-1.5 rounded-md px-2 py-0.5 system-xs-medium whitespace-nowrap',
        sourceBadgeColors[source],
      )}
    >
      <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', sourceColors[source])} />
      {label}
    </span>
  )
}

function Records({
  dates,
  selected,
  count,
}: {
  dates: number[]
  selected: DemoApp[]
  count: number
}) {
  const { t } = useTranslation(['common', 'appLog', 'app'])
  const labels = useSourceLabels()
  const [page, setPage] = useState(1)
  const pageSize = 10
  const offset = (page - 1) * pageSize
  const totalPages = Math.ceil(count / pageSize)
  const events = getPage(dates, selected, offset, pageSize)
  return (
    <>
      <table className="mt-3 w-full border-collapse text-start system-xs-regular text-text-secondary">
        <thead className="system-2xs-medium-uppercase tracking-wide text-text-tertiary">
          <tr className="h-8">
            <th className="rounded-s-lg bg-background-section-burn ps-2.5 pe-2 text-start font-medium whitespace-nowrap">
              {t(($) => $['detail.time'], { ns: 'appLog' })} · UTC+8
            </th>
            <th className="bg-background-section-burn pe-2 text-start font-medium whitespace-nowrap">
              {t(($) => $['appSelector.label'], { ns: 'app' })}
            </th>
            <th className="hidden bg-background-section-burn pe-2 text-start font-medium whitespace-nowrap sm:table-cell">
              {t(($) => $['table.header.triggered_from'], { ns: 'appLog' })}
            </th>
            <th className="rounded-e-lg bg-background-section-burn pe-2.5 text-end font-medium whitespace-nowrap">
              {t(($) => $['marketplace.template.usageCount'], { ns: 'app' })}
            </th>
          </tr>
        </thead>
        <tbody>
          {events.map(({ app, time }) => (
            <tr
              key={app.id + time}
              className="h-12 border-b border-divider-subtle transition-colors last:border-b-0 hover:bg-state-base-hover/60"
            >
              <td className="ps-2.5 pe-2 whitespace-nowrap text-text-secondary tabular-nums">
                {time}
              </td>
              <td className="py-2 pe-2">
                <ResourceName
                  resource={app}
                  subtitle={
                    <span className="mt-0.5 inline-flex items-center gap-1 system-2xs-regular text-text-tertiary sm:hidden">
                      <span
                        aria-hidden
                        className={cn('size-1.5 shrink-0 rounded-full', sourceColors[app.source])}
                      />
                      {labels[app.source]}
                    </span>
                  }
                />
              </td>
              <td className="hidden pe-2 sm:table-cell">
                <SourceTag source={app.source} label={labels[app.source]} />
              </td>
              <td className="pe-2.5 text-end system-xs-semibold text-text-primary tabular-nums">
                1
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="sticky bottom-0 -mx-4 mt-2 flex items-center justify-between gap-2 border-t border-divider-regular bg-components-panel-bg/95 px-4 py-2.5 system-xs-regular text-text-tertiary tabular-nums backdrop-blur-xs sm:-mx-6 sm:px-6">
        <span className="system-xs-medium text-text-tertiary">
          {formatCount(offset + 1)}–{formatCount(offset + events.length)} / {formatCount(count)}
        </span>
        <div className="flex items-center gap-0.5 rounded-[10px] bg-background-section-burn p-0.5">
          <IconButton
            variant="secondary"
            size="sm"
            className="size-7"
            aria-label={t(($) => $['pagination.previous'], { ns: 'common' })}
            disabled={page === 1}
            onClick={() => setPage(page - 1)}
          >
            <span aria-hidden className="i-ri-arrow-left-s-line size-4" />
          </IconButton>
          <span className="inline-flex min-w-13 items-center justify-center gap-1 px-2 system-xs-medium text-text-secondary">
            <span>{page}</span>
            <span className="text-text-quaternary">/</span>
            <span>{totalPages}</span>
          </span>
          <IconButton
            variant="secondary"
            size="sm"
            className="size-7"
            aria-label={t(($) => $['pagination.next'], { ns: 'common' })}
            disabled={offset + pageSize >= count}
            onClick={() => setPage(page + 1)}
          >
            <span aria-hidden className="i-ri-arrow-right-s-line size-4" />
          </IconButton>
        </div>
      </div>
    </>
  )
}

export type UsageFilters = {
  source?: Source
  day?: number
  app?: DemoApp
}

type ListProps = {
  dates: number[]
  filters: UsageFilters
  onFilter: (filters: UsageFilters) => void
}

export function UsageList({ dates, filters, onFilter }: ListProps) {
  const { day, source, app: appFilter } = filters
  const { t, i18n } = useTranslation(['app', 'appLog', 'common', 'billing'])
  const labels = useSourceLabels()
  const [details, setDetails] = useState(false)
  const selected = apps.filter(
    (app) => (!source || app.source === source) && (!appFilter || app === appFilter),
  )
  const ranking = selected
    .map((app) => ({ app, count: usage(app, dates) }))
    .filter((item) => item.count > 0)
    .sort((a, b) => b.count - a.count)
  const total = ranking.reduce((sum, item) => sum + item.count, 0)
  const chips = [
    {
      key: 'day' as const,
      label: day ? formatDay(day) : undefined,
      prefix: <span aria-hidden className="i-ri-calendar-line size-3 opacity-80" />,
    },
    {
      key: 'source' as const,
      label: source ? labels[source] : undefined,
      prefix: source ? (
        <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', sourceColors[source])} />
      ) : null,
    },
    {
      key: 'app' as const,
      label: appFilter
        ? i18n.language.startsWith('zh')
          ? appFilter.zh
          : appFilter.name
        : undefined,
      prefix: appFilter ? (
        <span aria-hidden className={cn('size-3 opacity-80', appFilter.icon)} />
      ) : null,
    },
  ]
  return (
    <Tabs
      className="flex min-h-0 flex-1 flex-col"
      value={details ? 'records' : 'apps'}
      onValueChange={(tab) => {
        setDetails(tab === 'records')
        onFilter({ day, source })
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-divider-regular">
        <TabsList aria-label={t(($) => $['usagePage.triggerEvents'], { ns: 'billing' })}>
          <TabsTab value="apps" className="gap-1.5 transition-colors hover:text-text-secondary">
            <span aria-hidden className="i-ri-bar-chart-horizontal-line size-4" />
            {t(($) => $['appSelector.label'], { ns: 'app' })}
          </TabsTab>
          <TabsTab value="records" className="gap-1.5 transition-colors hover:text-text-secondary">
            <span aria-hidden className="i-ri-list-check size-4" />
            {t(($) => $['runDetail.fileListDetail'], { ns: 'appLog' })}
          </TabsTab>
          <TabsIndicator />
        </TabsList>
        <div className="flex flex-wrap items-center gap-1.5 py-1.5 system-xs-medium text-text-secondary">
          {chips.map(
            ({ key, label, prefix }) =>
              label && (
                <button
                  key={key}
                  type="button"
                  onClick={() => onFilter({ ...filters, [key]: undefined })}
                  className="inline-flex items-center gap-1 rounded-md border border-divider-accent bg-state-accent-hover px-2 py-0.5 text-text-accent outline-state-accent-solid transition-colors hover:bg-state-accent-hover-alt focus-visible:outline-2"
                >
                  {prefix}
                  <span>{label}</span>
                  <span aria-hidden className="i-ri-close-line size-3.5 opacity-75" />
                  <span className="sr-only">
                    {t(($) => $['operation.clear'], { ns: 'common' })}
                  </span>
                </button>
              ),
          )}
          <Badge size="md">{formatCount(total)}</Badge>
        </div>
      </div>
      <TabsPanel value="apps" className="pb-5">
        <div className="mt-3 grid h-8 grid-cols-[minmax(0,1fr)_5.25rem_3.25rem_1rem] items-center gap-2 rounded-lg bg-background-section-burn px-2.5 system-2xs-medium-uppercase tracking-wide text-text-tertiary sm:grid-cols-[minmax(0,1fr)_7.5rem_30%_4.5rem_1rem]">
          <span>{t(($) => $['appSelector.label'], { ns: 'app' })}</span>
          <span className="hidden sm:block">
            {t(($) => $['table.header.triggered_from'], { ns: 'appLog' })}
          </span>
          <span className="text-end">%</span>
          <span className="text-end">
            {t(($) => $['marketplace.template.usageCount'], { ns: 'app' })}
          </span>
        </div>
        <div className="mt-1">
          {ranking.map(({ app, count }) => (
            <div key={app.id} className="border-b border-divider-subtle py-0.5 last:border-b-0">
              <button
                type="button"
                className="group grid min-h-12 w-full grid-cols-[minmax(0,1fr)_5.25rem_3.25rem_1rem] items-center gap-2 rounded-lg px-2.5 py-2 text-start system-xs-regular text-text-secondary tabular-nums outline-state-accent-solid transition-colors hover:bg-state-base-hover focus-visible:outline-2 sm:grid-cols-[minmax(0,1fr)_7.5rem_30%_4.5rem_1rem]"
                onClick={() => {
                  onFilter({ day, source, app })
                  setDetails(true)
                }}
              >
                <span className="min-w-0">
                  <ResourceName
                    resource={app}
                    subtitle={
                      <span className="mt-0.5 inline-flex items-center gap-1 system-2xs-regular text-text-tertiary sm:hidden">
                        <span
                          aria-hidden
                          className={cn('size-1.5 shrink-0 rounded-full', sourceColors[app.source])}
                        />
                        {labels[app.source]}
                      </span>
                    }
                  />
                </span>
                <span className="hidden sm:block">
                  <SourceTag source={app.source} label={labels[app.source]} />
                </span>
                <UsageShare count={count} total={total} color={sourceColors[app.source]} />
                <span className="text-end system-sm-semibold text-text-primary">
                  {formatCount(count)}
                </span>
                <span
                  aria-hidden
                  className="i-ri-arrow-right-s-line size-4 text-text-quaternary transition-transform group-hover:translate-x-0.5 group-hover:text-text-accent"
                />
              </button>
            </div>
          ))}
        </div>
      </TabsPanel>
      <TabsPanel value="records" className="flex min-h-0 flex-1 flex-col">
        {total > 0 && (
          <Records
            key={dates.join() + source + appFilter?.id}
            dates={dates}
            selected={selected}
            count={total}
          />
        )}
      </TabsPanel>
      {!total && (
        <div className="flex flex-col items-center justify-center gap-2 py-12 text-center system-sm-regular text-text-tertiary">
          <span aria-hidden className="i-ri-inbox-2-line size-8 text-text-empty-state-icon" />
          <span>{t(($) => $.noData, { ns: 'common' })}</span>
        </div>
      )}
    </Tabs>
  )
}
