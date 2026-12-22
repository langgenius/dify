import type { HostedCreditsLedgerEntryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { modelNameMap } from '@/app/components/header/account-setting/model-provider-page/utils'
import useTimestamp from '@/hooks/use-timestamp'
import { activityLabels } from './activity'
import { exactCredits } from './format'

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="system-xs-medium text-text-tertiary">{label}</dt>
      <dd className="mt-1 system-sm-regular wrap-anywhere text-text-secondary tabular-nums">
        {children}
      </dd>
    </div>
  )
}

function ActivityDetails({ entry }: { entry: HostedCreditsLedgerEntryResponse }) {
  const { t } = useTranslation(['billing'])
  const { formatDate } = useTimestamp()
  const meta = entry.detail_meta
  if (entry.entry_type === 'invocation_commit') {
    const invocation = entry.invocation
    if (!invocation) return null
    const { provider } = invocation
    const name =
      Object.entries(modelNameMap).find(([path]) => path === provider)?.[1] ??
      provider.split('/').at(-1)
    return (
      <>
        <Detail label={t(($) => $['hostedCredits.provider'])}>
          {name && name !== provider && <>{name} · </>}
          <bdi dir="ltr">{provider}</bdi>
        </Detail>
        {(['input', 'output'] as const).map((direction) => {
          const count = invocation[`actual_${direction}_tokens`]
          const rate = invocation[`applied_${direction}_rate`]
          if (count == null && rate == null) return null
          return (
            <Detail key={direction} label={t(($) => $[`hostedCredits.${direction}`])}>
              {count != null &&
                t(($) => $['hostedCredits.tokens'], {
                  amount: BigInt(count).toLocaleString('en-US'),
                })}
              {count != null && rate != null && ' · '}
              {rate != null && t(($) => $['hostedCredits.rate'], { amount: rate })}
            </Detail>
          )
        })}
      </>
    )
  }

  let source = meta?.reason || meta?.source
  if (entry.entry_type === 'grant') {
    const plan =
      meta?.plan ??
      (entry.source_type === 'education_grant'
        ? 'education'
        : entry.bucket === 'trial'
          ? 'sandbox'
          : undefined)
    if (plan === 'sandbox') source = t(($) => $['hostedCredits.sandbox'])
    if (plan === 'professional' || plan === 'team' || plan === 'education') {
      source = t(($) => $['hostedCredits.allowance'], {
        plan:
          plan === 'education'
            ? t(($) => $['hostedCredits.education'])
            : t(($) => $[`plans.${plan}.name`]),
      })
    }
  }
  if (entry.entry_type === 'cycle_rollover_debt') {
    source =
      meta?.from_period_start && meta.from_period_end
        ? [meta.from_period_start, meta.from_period_end]
            .map((date) => formatDate(date, 'YYYY-MM-DD'))
            .join(' – ')
        : t(($) => $['hostedCredits.previous'])
  }
  if (entry.entry_type === 'debt_offset' && source === 'outstanding_balance') {
    source = t(($) => $['hostedCredits.outstanding'])
  }
  return source ? <Detail label={t(($) => $['hostedCredits.source'])}>{source}</Detail> : null
}

export function LedgerRow({
  entry,
  expanded,
  onToggle,
}: {
  entry: HostedCreditsLedgerEntryResponse
  expanded: boolean
  onToggle: () => void
}) {
  const { t } = useTranslation(['billing', 'common'])
  const { formatDate } = useTimestamp()
  const detailId = useId()
  const usage = entry.entry_type === 'invocation_commit'
  const app = usage ? entry.app_name || '—' : t(($) => $['userProfile.workspace'], { ns: 'common' })
  // A separate debt-offset record can have zero net delta because the grant was already netted.
  const amount =
    entry.entry_type === 'debt_offset' && entry.amount_delta === '0' && entry.debt_offset_amount
      ? -BigInt(entry.debt_offset_amount)
      : entry.amount_delta
  const activity = t(($) => $[activityLabels[entry.entry_type]], { ns: 'billing' })
  return (
    <>
      <tr
        className={cn(
          'relative border-t border-divider-subtle hover:bg-state-base-hover',
          expanded && 'bg-state-accent-hover',
        )}
      >
        <td className="px-2 py-3 whitespace-nowrap">
          <time dateTime={entry.created_at}>{formatDate(entry.created_at, 'MMM D · HH:mm')}</time>
        </td>
        <td className="max-w-48 px-2 py-3 wrap-anywhere">{app}</td>
        <td className="max-w-60 px-2 py-3 system-sm-medium wrap-anywhere text-text-primary">
          {usage ? entry.invocation?.model_name || '—' : '—'}
        </td>
        <td className="px-2 py-3">{activity}</td>
        <td className="px-2 py-3 text-end">
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls={expanded ? detailId : undefined}
            onClick={onToggle}
            className="inline-flex items-center gap-1.5 rounded-sm whitespace-nowrap tabular-nums after:absolute after:inset-0 focus-visible:outline-2 focus-visible:outline-state-accent-solid"
          >
            <span className="sr-only">{activity} </span>
            <bdi dir="ltr">{exactCredits(amount, true)}</bdi>
            <span
              aria-hidden
              className={cn(
                'size-4',
                expanded
                  ? 'i-ri-arrow-down-s-line text-text-accent'
                  : 'i-ri-arrow-right-s-line text-text-tertiary rtl:rotate-180',
              )}
            />
          </button>
        </td>
      </tr>
      {expanded && (
        <tr id={detailId} className="border-t border-divider-subtle bg-background-section">
          <td colSpan={5} className="p-4">
            <dl className="grid grid-cols-3 gap-4">
              <Detail label={t(($) => $['hostedCredits.time'], { ns: 'billing' })}>
                <time dateTime={entry.created_at}>
                  {formatDate(entry.created_at, 'YYYY-MM-DD HH:mm:ss')}
                </time>
              </Detail>
              <Detail label={t(($) => $['hostedCredits.balanceAfter'], { ns: 'billing' })}>
                <bdi dir="ltr">{exactCredits(entry.balance_after)}</bdi>
              </Detail>
              <ActivityDetails entry={entry} />
            </dl>
          </td>
        </tr>
      )}
    </>
  )
}
