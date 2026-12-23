import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import { queryOptions } from '@tanstack/react-query'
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

export const WORKSPACE_UNAVAILABLE_PATH = '/workspace-unavailable'

export function isWorkspaceUnavailable(profile: GetAccountProfileResponse) {
  return (
    profile.current_workspace_member_status === 'disabled' ||
    profile.current_workspace_member_status === null
  )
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
