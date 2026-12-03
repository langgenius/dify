import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import { queryOptions, useQuery } from '@tanstack/react-query'
import { IS_DEV } from '@/config'
import { consoleClient, consoleQuery } from '@/service/console'
import { isUnauthorizedError } from '@/service/http-error'

export type UserProfileWithMeta = {
  profile: GetAccountProfileResponse
  meta: {
    currentVersion: string | null
    currentEnv: string | null
  }
}

export const userProfileQueryOptions = () =>
  queryOptions({
    queryKey: consoleQuery.account.profile.get.key({ type: 'query' }),
    // Suspense consumers fail into the layout's error boundary, which shows the failure.
    meta: { errorToast: false },
    queryFn: async ({ signal }): Promise<UserProfileWithMeta> => {
      let responseHeaders: Headers | undefined
      const profile = await consoleClient.account.profile.get(undefined, {
        signal,
        context: {
          onResponseHeaders: (headers) => {
            responseHeaders = headers
          },
        },
      })
      return {
        profile,
        meta: {
          currentVersion: responseHeaders?.get('x-version') ?? null,
          currentEnv: IS_DEV ? 'DEVELOPMENT' : (responseHeaders?.get('x-env') ?? null),
        },
      }
    },
    retry: (failureCount, error) => !isUnauthorizedError(error) && failureCount < 3,
  })

export const getBrowserTimezone = () =>
  new Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

const userTimezoneQueryOptions = () =>
  queryOptions({
    ...userProfileQueryOptions(),
    select: ({ profile }) => profile.timezone || getBrowserTimezone(),
  })

export function useAccountTimezone({ enabled = true }: { enabled?: boolean } = {}) {
  const { data, isError } = useQuery({
    ...userTimezoneQueryOptions(),
    enabled,
  })
  return data ?? (isError ? getBrowserTimezone() : undefined)
}
