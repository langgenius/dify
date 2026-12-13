import type { MeteredCreditBalanceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'

export function HostedCreditsDebtNotice({
  balance,
  compact = false,
}: {
  balance: MeteredCreditBalanceResponse
  compact?: boolean
}) {
  const { t } = useTranslation(['billing'])

  if (balance.debt_amount === '0' && !balance.signed_balance.startsWith('-')) return null

  return (
    <p
      className={cn(
        'rounded-md bg-state-warning-hover px-2 py-1.5 text-text-warning',
        compact ? 'system-xs-regular' : 'system-sm-regular',
      )}
    >
      {t(($) => $['hostedCredits.debtNotice'], { amount: balance.display_debt_amount })}
    </p>
  )
}
