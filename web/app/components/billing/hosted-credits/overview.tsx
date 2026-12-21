import type { MeteredCreditBalanceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import useTimestamp from '@/hooks/use-timestamp'
import { HostedCreditsDebtNotice } from './debt-notice'
import { creditUsage, exactCredits, overviewCredits } from './format'

type OverviewProps = {
  balance: MeteredCreditBalanceResponse
  nextReset?: number
  info: string
  providers: ReactNode
  onViewUsage?: () => void
}

function Amount({
  value,
  kind,
}: {
  value: bigint | string
  kind: 'remaining' | 'used' | 'included'
}) {
  const { t } = useTranslation(['billing'])
  const primary = kind === 'remaining'
  return (
    <Popover>
      <PopoverTrigger
        openOnHover
        className={cn(
          'inline-flex flex-wrap items-baseline gap-x-1 system-sm-regular text-text-tertiary',
          primary && 'gap-x-2',
          kind === 'used' && 'text-text-primary',
        )}
      >
        <bdi
          dir="ltr"
          className={cn(
            'tabular-nums decoration-text-quaternary underline-offset-4 hover:underline hover:decoration-dotted',
            primary && 'text-2xl leading-tight font-bold text-text-primary',
          )}
        >
          {overviewCredits(value)}
        </bdi>
        {t(($) => $[`hostedCredits.${kind}`])}
      </PopoverTrigger>
      <PopoverContent
        side="top"
        aria-label={t(($) => $['hostedCredits.title'], { ns: 'billing' })}
        className="rounded-lg bg-gray-900 px-2 py-1.5 system-xs-medium text-text-primary-on-surface"
      >
        {t(($) => $[`hostedCredits.${kind}Exact`], { amount: exactCredits(value) })}
      </PopoverContent>
    </Popover>
  )
}

export function CreditsOverview({
  balance,
  nextReset,
  info,
  providers,
  onViewUsage,
}: OverviewProps) {
  const { t } = useTranslation(['billing', 'common', 'modelProvider'])
  const { formatMonthDay } = useTimestamp()
  const { used, percent, low, exhausted } = creditUsage(
    balance.signed_balance,
    balance.effective_quota,
  )
  const title = t(($) => $['hostedCredits.title'], { ns: 'billing' })
  const trial = balance.bucket === 'trial'
  const reset = balance.period_end ? Date.parse(balance.period_end) / 1000 : nextReset

  return (
    <section
      aria-label={title}
      className="flex min-w-0 flex-col gap-2 rounded-xl border border-divider-regular bg-background-default-subtle px-4 pt-2.5 pb-3.5 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex flex-wrap items-center gap-2 system-xs-regular text-text-tertiary">
          <h2 className="system-sm-semibold uppercase">{title}</h2>
          <Infotip>
            <InfotipTrigger aria-label={title} />
            <InfotipContent aria-label={title}>{info}</InfotipContent>
          </Infotip>
          {(trial || !!reset) && <span aria-hidden className="h-3 w-px bg-divider-regular" />}
          {trial ? (
            <>
              <span className="rounded-sm border border-divider-deep px-1 py-0.5 system-2xs-medium uppercase">
                {t(($) => $['hostedCredits.trial'], { ns: 'billing' })}
              </span>
              {!balance.is_unlimited && exhausted && balance.exhausted_at && (
                <span>
                  {t(($) => $['modelProvider.ranOutDate'], {
                    ns: 'modelProvider',
                    date: formatMonthDay(Date.parse(balance.exhausted_at) / 1000),
                  })}
                </span>
              )}
            </>
          ) : reset ? (
            <span>
              {t(($) => $['hostedCredits.resets'], { ns: 'billing', date: formatMonthDay(reset) })}
            </span>
          ) : null}
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          {providers}
          {onViewUsage && (
            <Button variant="ghost" size="sm" className="text-text-accent" onClick={onViewUsage}>
              {t(($) => $['hostedCredits.view'], { ns: 'billing' })}
              <span aria-hidden className="i-ri-arrow-right-s-line size-4 rtl:rotate-180" />
            </Button>
          )}
        </div>
      </div>
      {balance.is_unlimited ? (
        <span className="system-xl-semibold text-text-primary">
          {t(($) => $['license.unlimited'], { ns: 'common' })}
        </span>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <Amount kind="remaining" value={balance.signed_balance} />
            <div className="flex flex-wrap items-baseline gap-1 system-sm-regular text-text-tertiary">
              <Amount kind="used" value={used} />
              <span aria-hidden>/</span>
              <Amount kind="included" value={balance.effective_quota} />
            </div>
          </div>
          <div
            role="progressbar"
            aria-label={title}
            aria-valuenow={percent}
            className="h-1.5 overflow-hidden rounded-sm bg-background-body"
          >
            <div
              style={{ width: `${percent}%` }}
              className={cn(
                'h-full rounded-sm',
                exhausted
                  ? 'bg-components-progress-error-progress'
                  : low
                    ? 'bg-components-progress-warning-progress'
                    : 'bg-state-accent-solid',
              )}
            />
          </div>
          {(low || exhausted) && (
            <div role="status" className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span
                className={cn(
                  'inline-flex items-center gap-1 system-xs-medium',
                  exhausted ? 'text-text-destructive' : 'text-text-warning',
                )}
              >
                <span aria-hidden className="i-ri-alert-fill size-3.5" />
                {exhausted
                  ? t(($) => $['modelProvider.selector.creditsExhausted'], { ns: 'modelProvider' })
                  : t(($) => $['hostedCredits.low'], { ns: 'billing' })}
              </span>
              <HostedCreditsDebtNotice balance={balance} />
            </div>
          )}
        </>
      )}
    </section>
  )
}
