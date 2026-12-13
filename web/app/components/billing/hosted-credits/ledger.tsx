import type {
  HostedCreditsLedgerEntry,
  HostedCreditsLedgerEntryType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'

const entryLabels = {
  grant: 'hostedCredits.entry.grant',
  debt_offset: 'hostedCredits.entry.debtOffset',
  invocation_commit: 'hostedCredits.entry.invocation',
  cycle_rollover_debt: 'hostedCredits.entry.rollover',
  test_grant: 'hostedCredits.entry.testGrant',
  admin_adjust: 'hostedCredits.entry.adjustment',
} as const satisfies Record<HostedCreditsLedgerEntryType, string>

const showCrossBucketTransfer = (source: HostedCreditsLedgerEntry['source_type']) =>
  source === 'hosted_cross_bucket_debt_in' ||
  source === 'hosted_cross_bucket_debt_out' ||
  source === 'hosted_late_trial_debt_in' ||
  source === 'hosted_late_trial_debt_out' ||
  source === 'hosted_upgrade_carry_in'

function formatMicroCredits(raw: string) {
  const signed = raw.startsWith('-')
  const digits = (signed ? raw.slice(1) : raw).padStart(7, '0')
  return `${signed ? '-' : ''}${digits.slice(0, -6)}.${digits.slice(-6)}`
}

function LedgerRow({ entry }: { entry: HostedCreditsLedgerEntry }) {
  const { t } = useTranslation(['billing'])
  const { formatDate } = useTimestamp()
  const invocation = entry.invocation
  const debtOffset = entry.entry_type === 'debt_offset'
  const amount = debtOffset
    ? (entry.display_debt_offset_amount ??
      (entry.debt_offset_amount == null ? '—' : formatMicroCredits(entry.debt_offset_amount)))
    : entry.display_amount_delta
  const label = showCrossBucketTransfer(entry.source_type)
    ? 'hostedCredits.entry.transfer'
    : entryLabels[entry.entry_type]

  return (
    <tr className="border-t border-divider-subtle">
      <td className="px-3 py-2 align-top">
        <div className="system-sm-medium text-text-primary">{t(($) => $[label])}</div>
        <time dateTime={entry.created_at} className="system-xs-regular text-text-tertiary">
          {formatDate(entry.created_at, 'YYYY-MM-DD HH:mm:ss')}
        </time>
      </td>
      <td className="px-3 py-2 align-top">
        {invocation ? (
          <div className="space-y-0.5 system-xs-regular text-text-secondary">
            <div className="system-sm-medium wrap-break-word text-text-primary">
              {invocation.model_name}
            </div>
            <div className="wrap-break-word">{invocation.provider}</div>
            <div>
              {t(($) => $['hostedCredits.tokens'], {
                input: invocation.actual_input_tokens ?? '—',
                output: invocation.actual_output_tokens ?? '—',
              })}
            </div>
            <div className="wrap-break-word">
              {t(($) => $['hostedCredits.priceVersion'], { id: invocation.price_version_id })}
            </div>
            {(invocation.applied_input_rate != null || invocation.applied_output_rate != null) && (
              <div>
                {t(($) => $['hostedCredits.rates'], {
                  input: invocation.applied_input_rate ?? '—',
                  output: invocation.applied_output_rate ?? '—',
                })}
              </div>
            )}
          </div>
        ) : (
          '—'
        )}
      </td>
      <td className="px-3 py-2 text-end align-top tabular-nums">
        <bdi dir="ltr" className="wrap-anywhere">
          {amount}
        </bdi>
        {debtOffset && (
          <div className="system-xs-regular text-text-tertiary">
            {t(($) => $['hostedCredits.offsetAmount'])}
          </div>
        )}
      </td>
      <td className="px-3 py-2 text-end align-top tabular-nums">
        <bdi dir="ltr" className="wrap-anywhere">
          {entry.display_balance_after}
        </bdi>
      </td>
    </tr>
  )
}

export function HostedCreditsLedger() {
  const { t } = useTranslation(['billing', 'common', 'workflow'])
  const [entryType, setEntryType] = useState<HostedCreditsLedgerEntryType | undefined>()
  const ledger = useInfiniteQuery(
    consoleQuery.workspaces.current.hostedCredits.ledger.get.infiniteOptions({
      input: (pageParam: string) => ({
        query: {
          limit: 20,
          entry_type: entryType,
          ...(pageParam ? { cursor: pageParam } : {}),
        },
      }),
      initialPageParam: '',
      getNextPageParam: (page) => (page.has_more ? page.next_cursor : undefined),
      meta: { errorToast: false },
    }),
  )
  const entries = ledger.data?.pages.flatMap((page) => page.entries) ?? []

  return (
    <div className="mt-4 flex flex-col gap-3">
      <label className="flex flex-wrap items-center gap-2 system-sm-medium text-text-secondary">
        {t(($) => $['hostedCredits.activity'], { ns: 'billing' })}
        <select
          className="border-components-input-border-default h-8 rounded-lg border bg-components-input-bg-normal px-2 text-text-primary"
          value={entryType ?? ''}
          onChange={(event) => {
            const value = event.currentTarget.value
            setEntryType(
              Object.hasOwn(entryLabels, value)
                ? (value as HostedCreditsLedgerEntryType)
                : undefined,
            )
          }}
        >
          <option value="">{t(($) => $['hostedCredits.allActivity'], { ns: 'billing' })}</option>
          {Object.entries(entryLabels).map(([value, key]) => (
            <option key={value} value={value}>
              {t(($) => $[key], { ns: 'billing' })}
            </option>
          ))}
        </select>
      </label>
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
            size="small"
            variant="secondary"
            onClick={() => {
              void (ledger.isFetchNextPageError ? ledger.fetchNextPage() : ledger.refetch())
            }}
          >
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {ledger.isSuccess && entries.length === 0 && !ledger.hasNextPage && (
        <p className="system-sm-regular text-text-tertiary">
          {t(($) => $['hostedCredits.empty'], { ns: 'billing' })}
        </p>
      )}
      {entries.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-divider-subtle">
          <table className="w-full min-w-128 table-fixed system-sm-regular text-text-secondary">
            <caption className="sr-only">
              {t(($) => $['hostedCredits.ledger'], { ns: 'billing' })}
            </caption>
            <thead className="border-divider-subtle bg-background-section-burn text-start system-xs-medium">
              <tr>
                <th scope="col" className="w-1/4 px-3 py-2 text-start">
                  {t(($) => $['hostedCredits.activity'], { ns: 'billing' })}
                </th>
                <th scope="col" className="px-3 py-2 text-start">
                  {t(($) => $['hostedCredits.usage'], { ns: 'billing' })}
                </th>
                <th scope="col" className="w-1/6 px-3 py-2 text-end">
                  {t(($) => $['hostedCredits.change'], { ns: 'billing' })}
                </th>
                <th scope="col" className="w-1/6 px-3 py-2 text-end">
                  {t(($) => $['hostedCredits.balanceAfter'], { ns: 'billing' })}
                </th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <LedgerRow key={entry.id} entry={entry} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {ledger.hasNextPage && (
        <Button
          size="small"
          variant="secondary"
          className="self-start"
          disabled={ledger.isFetching}
          onClick={() => void ledger.fetchNextPage()}
        >
          {ledger.isFetchingNextPage
            ? t(($) => $.loading, { ns: 'common' })
            : t(($) => $['common.loadMore'], { ns: 'workflow' })}
        </Button>
      )}
    </div>
  )
}
