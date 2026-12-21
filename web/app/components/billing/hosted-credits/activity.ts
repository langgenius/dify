import type { HostedCreditsLedgerEntryType } from '@dify/contracts/api/console/workspaces/types.gen'

export const activityLabels = {
  grant: 'hostedCredits.entry.grant',
  debt_offset: 'hostedCredits.entry.debtOffset',
  invocation_commit: 'hostedCredits.entry.invocation',
  cycle_rollover_debt: 'hostedCredits.entry.rollover',
  test_grant: 'hostedCredits.entry.testGrant',
  admin_adjust: 'hostedCredits.entry.adjustment',
} as const satisfies Record<HostedCreditsLedgerEntryType, string>
