'use client'
import { useQuery } from '@tanstack/react-query'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { getBrowserTimezone } from '@/utils/browser-timezone'

export const getFallbackTimezone = () => getBrowserTimezone() ?? 'UTC'

const isSupportedTimezone = (timeZone: string) => {
  try {
    return Boolean(new Intl.DateTimeFormat(undefined, { timeZone }).resolvedOptions().timeZone)
  } catch {
    return false
  }
}

export function useDisplayTimezone({ enabled = true }: { enabled?: boolean } = {}) {
  const { data, isError } = useQuery({
    ...userProfileQueryOptions(),
    select: ({ profile }) =>
      profile.timezone && isSupportedTimezone(profile.timezone)
        ? profile.timezone
        : getFallbackTimezone(),
    enabled,
  })
  return data ?? (isError ? getFallbackTimezone() : undefined)
}
