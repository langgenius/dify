import type { MeteredCreditBalanceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useTranslation } from 'react-i18next'
import { exactCredits, overviewCredits } from './format'

export function HostedCreditsDebtNotice({ balance }: { balance: MeteredCreditBalanceResponse }) {
  const { t } = useTranslation(['billing'])
  const signed = BigInt(balance.signed_balance)
  const debt = signed < 0n ? -signed : BigInt(balance.debt_amount)
  if (balance.is_unlimited || debt <= 0n) return null

  return (
    <Popover>
      <PopoverTrigger openOnHover className="text-start system-xs-regular text-text-warning">
        {t(($) => $['hostedCredits.debtNotice'], { amount: overviewCredits(debt) })}
      </PopoverTrigger>
      <PopoverContent
        side="top"
        aria-label={t(($) => $['hostedCredits.title'], { ns: 'billing' })}
        className="rounded-lg bg-gray-900 px-2 py-1.5 system-xs-medium text-text-primary-on-surface"
      >
        <bdi dir="ltr">{exactCredits(-debt)}</bdi>
      </PopoverContent>
    </Popover>
  )
}
