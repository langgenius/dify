import type { ModelProviderCreditsResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'

const selectTrialCredits = (creditPool: ModelProviderCreditsResponse) => {
  return {
    credits: creditPool.remaining_credits ?? 0,
    usedCredits: creditPool.quota_used ?? 0,
    totalCredits: creditPool.quota_limit ?? 0,
    isUnlimited: creditPool.is_unlimited,
    // The server answers without a balance while billing is down, and calls that exhausted.
    isKnown: creditPool.remaining_credits !== null,
    isExhausted: creditPool.remaining_credits !== null && creditPool.is_exhausted,
    exhaustedAt: creditPool.exhausted_at ?? undefined,
    nextCreditResetDate: creditPool.next_credit_reset_date ?? undefined,
  }
}

/** The workspace's AI credits, which only Dify Cloud has. An unknown balance is not an exhausted one. */
export const useTrialCredits = () => {
  const { data: isCloud } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  const {
    data: trialCredits,
    isLoading,
    isFetching,
    refetch,
  } = useQuery(
    consoleQuery.workspaces.current.modelProviders.credits.get.queryOptions({
      enabled: isCloud,
      select: selectTrialCredits,
    }),
  )

  return {
    credits: trialCredits?.credits ?? 0,
    usedCredits: trialCredits?.usedCredits ?? 0,
    totalCredits: trialCredits?.totalCredits ?? 0,
    isUnlimited: trialCredits?.isUnlimited ?? false,
    isKnown: trialCredits?.isKnown ?? false,
    isExhausted: trialCredits?.isExhausted ?? false,
    isLoading,
    isFetching,
    refetch,
    exhaustedAt: trialCredits?.exhaustedAt,
    nextCreditResetDate: trialCredits?.nextCreditResetDate,
  }
}
