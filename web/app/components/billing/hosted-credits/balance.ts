import type { MeteredCreditBalanceResponse } from '@dify/contracts/api/console/workspaces/types.gen'

export function isMeteredBalance(
  balance: MeteredCreditBalanceResponse | null | undefined,
): balance is MeteredCreditBalanceResponse {
  return balance?.is_metered_v2 === true && balance.unit_version === 'v2_micro_1e6'
}
