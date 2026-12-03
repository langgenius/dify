'use client'
import { useQuery } from '@tanstack/react-query'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { getBrowserTimezone } from '@/utils/timezone'

export const getFallbackTimezone = () => getBrowserTimezone() ?? 'UTC'

export function useDisplayTimezone({ enabled = true }: { enabled?: boolean } = {}) {
  const { data, isError } = useQuery({
    ...userProfileQueryOptions(),
    select: ({ profile }) => profile.timezone || getFallbackTimezone(),
    enabled,
  })
  return data ?? (isError ? getFallbackTimezone() : undefined)
}
