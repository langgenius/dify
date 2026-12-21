import type { HostedCreditsLedgerEntryType } from '@dify/contracts/api/console/workspaces/types.gen'
import type { CreditPeriod } from './dates'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { queryOptions, useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import dayjs from 'dayjs'
import { startTransition, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getFallbackTimezone, useDisplayTimezone } from '@/hooks/use-display-timezone'
import { consoleClient, consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { activityLabels } from './activity'
import { creditBounds } from './dates'
import { LedgerRow } from './ledger-row'
import { PeriodFilter } from './period-filter'

const workspace = consoleQuery.workspaces.current
const appNamesKey = workspace.hostedCredits.apps.get.key({ type: 'query' })
const activityTypes = Object.keys(activityLabels) as HostedCreditsLedgerEntryType[]

type Filters = {
  period: CreditPeriod
  activity: HostedCreditsLedgerEntryType | 'all'
  app: string
}

const defaults: Filters = { period: { kind: 'allTime' }, activity: 'all', app: 'all' }

function AppFilter({ app, onChange }: { app: string; onChange: (id: string) => void }) {
  const { t } = useTranslation(['billing', 'common'])
  const apps = useQuery(
    queryOptions({
      queryKey: appNamesKey,
      refetchOnMount: 'always',
      meta: { errorToast: false },
      queryFn: async ({ signal }) => {
        const names: [string, string][] = []
        let after: string | undefined
        do {
          const page = await consoleClient.workspaces.current.hostedCredits.apps.get(
            { query: { limit: 100, after } },
            { signal },
          )
          if (after && page.next_cursor && page.next_cursor <= after)
            throw new Error('Non-advancing workspace app cursor')
          names.push(...Object.entries(page.apps))
          after = page.next_cursor ?? undefined
        } while (after)
        return names.sort((a, b) => a[1].localeCompare(b[1]))
      },
    }),
  )
  const items = [
    { value: 'all', label: t(($) => $['hostedCredits.allApps'], { ns: 'billing' }) },
    ...(apps.data ?? []).map(([value, label]) => ({ value, label })),
  ]
  if (apps.isError)
    return (
      <Button variant="secondary" onClick={() => void apps.refetch()}>
        {t(($) => $['hostedCredits.allApps'], { ns: 'billing' })} ·{' '}
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    )
  return (
    <Select
      items={items}
      value={app}
      disabled={apps.isPending}
      onValueChange={(value) => {
        if (value) onChange(value)
      }}
    >
      <SelectTrigger
        aria-label={t(($) => $['hostedCredits.app'], { ns: 'billing' })}
        className="w-40 max-w-full"
      >
        <SelectValue />
        <SelectIcon />
      </SelectTrigger>
      <SelectContent>
        {items.map(({ value, label }) => (
          <SelectItem key={value} value={value}>
            <SelectItemText className="max-w-72 truncate">{label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function HostedCreditsLedger() {
  const { t } = useTranslation(['billing', 'common', 'workflow'])
  const queryClient = useQueryClient()
  const zone = useDisplayTimezone() ?? getFallbackTimezone()
  const today = dayjs().tz(zone).format('YYYY-MM-DD')
  const [filters, setFilters] = useState(defaults)
  const [expanded, setExpanded] = useState<string | null>(null)
  const { period, activity, app } = filters
  const change = (update: Partial<Filters>) =>
    startTransition(() => {
      setExpanded(null)
      setFilters((previous) => ({ ...previous, ...update }))
    })

  // Opening usage must also refresh the shared sidebar and provider balances, even while cached.
  const summary = useQuery(workspace.summary.get.queryOptions({ refetchOnMount: 'always' }))
  const credits = useQuery(
    workspace.modelProviders.credits.get.queryOptions({ refetchOnMount: 'always' }),
  )
  const bounds = creditBounds(period, zone, today)
  const ledger = useInfiniteQuery(
    workspace.hostedCredits.ledger.get.infiniteOptions({
      input: (cursor: string) => ({
        query: {
          limit: 20,
          ...bounds,
          ...(activity !== 'all' ? { entry_type: activity } : {}),
          ...(app !== 'all' ? { app_id: app } : {}),
          ...(cursor ? { cursor } : {}),
        },
      }),
      initialPageParam: '',
      getNextPageParam: (page) => (page.has_more ? page.next_cursor : undefined),
      meta: { errorToast: false },
      // A discarded filter must not restore an old cursor chain on re-selection.
      gcTime: 0,
      refetchOnMount: 'always',
    }),
  )
  const refresh = () => {
    void summary.refetch()
    void credits.refetch()
    void ledger.refetch()
    void invalidateQueryKeys(queryClient, [appNamesKey], { exact: true })
  }
  const entries = ledger.data?.pages.flatMap((page) => page.entries) ?? []
  const activityItems = [
    { value: 'all' as const, label: t(($) => $['hostedCredits.allActivity'], { ns: 'billing' }) },
    ...activityTypes.map((value) => ({
      value,
      label: t(($) => $[activityLabels[value]], { ns: 'billing' }),
    })),
  ]
  const title = t(($) => $['hostedCredits.ledger'], { ns: 'billing' })

  return (
    <section aria-label={title} className="mt-6 flex min-w-0 flex-col gap-3 pb-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          <h2 className="title-lg-semi-bold text-text-primary">{title}</h2>
          <IconButton
            size="sm"
            aria-label={t(($) => $['hostedCredits.refresh'], { ns: 'billing' })}
            disabled={ledger.isFetching}
            onClick={refresh}
          >
            <span aria-hidden className="i-ri-refresh-line size-4" />
          </IconButton>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <PeriodFilter period={period} today={today} onChange={(period) => change({ period })} />
          <Select<Filters['activity']>
            items={activityItems}
            value={activity}
            onValueChange={(value) => {
              if (value) change({ activity: value })
            }}
          >
            <SelectTrigger
              aria-label={t(($) => $['hostedCredits.activity'], { ns: 'billing' })}
              className="w-48 max-w-full"
            >
              <SelectValue />
              <SelectIcon />
            </SelectTrigger>
            <SelectContent>
              {activityItems.map(({ value, label }) => (
                <SelectItem key={value} value={value}>
                  <SelectItemText>{label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <AppFilter app={app} onChange={(app) => change({ app })} />
        </div>
      </div>
      {ledger.isPending && (
        <p role="status" className="system-sm-regular text-text-tertiary">
          {t(($) => $.loading, { ns: 'common' })}
        </p>
      )}
      {ledger.isError && (
        <div
          role="status"
          className="flex items-center gap-2 system-sm-regular text-text-destructive"
        >
          {t(($) => $['errors.unavailable'], { ns: 'billing' })}
          <Button
            size="sm"
            variant="secondary"
            onClick={ledger.isFetchNextPageError ? () => void ledger.fetchNextPage() : refresh}
          >
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {ledger.isSuccess && !entries.length && !ledger.hasNextPage && (
        <div className="flex flex-col items-center gap-3 py-10 system-sm-regular text-text-tertiary">
          <p role="status">{t(($) => $['hostedCredits.empty'], { ns: 'billing' })}</p>
          <Button variant="secondary" size="sm" onClick={() => change(defaults)}>
            {t(($) => $['hostedCredits.clear'], { ns: 'billing' })}
          </Button>
        </div>
      )}
      {entries.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-divider-subtle">
          <table className="w-full min-w-160 text-start system-sm-regular text-text-secondary">
            <caption className="sr-only">{title}</caption>
            <thead className="bg-background-body system-xs-medium text-text-tertiary">
              <tr>
                <th scope="col" className="px-2 py-2.5 text-start">
                  {t(($) => $['hostedCredits.time'], { ns: 'billing' })}
                </th>
                <th scope="col" className="px-2 py-2.5 text-start">
                  {t(($) => $['hostedCredits.app'], { ns: 'billing' })}
                </th>
                <th scope="col" className="px-2 py-2.5 text-start">
                  {t(($) => $['hostedCredits.model'], { ns: 'billing' })}
                </th>
                <th scope="col" className="px-2 py-2.5 text-start">
                  {t(($) => $['hostedCredits.activity'], { ns: 'billing' })}
                </th>
                <th scope="col" className="py-2.5 ps-2 pe-7 text-end">
                  {t(($) => $['hostedCredits.credits'], { ns: 'billing' })}
                </th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <LedgerRow
                  key={entry.id}
                  entry={entry}
                  expanded={entry.id === expanded}
                  onToggle={() => setExpanded(entry.id === expanded ? null : entry.id)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {ledger.hasNextPage && (
        <Button
          size="sm"
          variant="secondary"
          className="self-center"
          disabled={ledger.isFetching}
          onClick={() => void ledger.fetchNextPage()}
        >
          {ledger.isFetchingNextPage
            ? t(($) => $.loading, { ns: 'common' })
            : t(($) => $['common.loadMore'], { ns: 'workflow' })}
        </Button>
      )}
    </section>
  )
}
