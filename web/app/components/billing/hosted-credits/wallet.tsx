import type { MeteredCreditBalanceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { HostedCreditsDebtNotice } from './debt-notice'
import { HostedCreditsLedger } from './ledger'

export function HostedCreditsWallet({
  balance,
  canViewLedger,
}: {
  balance: MeteredCreditBalanceResponse
  canViewLedger: boolean
}) {
  const { t } = useTranslation(['billing', 'common'])
  const [expanded, setExpanded] = useState(false)
  const titleId = useId()
  const ledgerId = useId()

  return (
    <section aria-labelledby={titleId} className="mb-3 rounded-xl border border-divider-subtle p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 id={titleId} className="system-md-semibold text-text-primary">
            {t(($) => $['hostedCredits.title'], { ns: 'billing' })}
          </h3>
          <div className="mt-1 flex flex-wrap items-baseline gap-x-2">
            <bdi dir="ltr" className="system-xl-semibold text-text-primary tabular-nums">
              {balance.is_unlimited
                ? t(($) => $['license.unlimited'], { ns: 'common' })
                : balance.display_signed_balance}
            </bdi>
            {!balance.is_unlimited && (
              <span className="system-sm-regular text-text-tertiary">
                {t(($) => $['hostedCredits.effectiveQuota'], {
                  ns: 'billing',
                  amount: balance.display_effective_quota,
                })}
              </span>
            )}
          </div>
        </div>
        {canViewLedger && (
          <Button
            size="small"
            variant="secondary"
            aria-expanded={expanded}
            aria-controls={ledgerId}
            onClick={() => setExpanded((value) => !value)}
          >
            {t(($) => $['hostedCredits.ledger'], { ns: 'billing' })}
          </Button>
        )}
      </div>
      <div className="mt-2 empty:hidden">
        <HostedCreditsDebtNotice balance={balance} />
      </div>
      {canViewLedger && (
        <div id={ledgerId} hidden={!expanded}>
          {expanded && <HostedCreditsLedger />}
        </div>
      )}
    </section>
  )
}
