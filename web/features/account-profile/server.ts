import type { UserProfileWithMeta } from './client'
import { ORPCError } from '@orpc/client'
import { queryOptions } from '@tanstack/react-query'
import { redirect } from '@/next/navigation'
import { consoleClient, consoleQuery } from '@/service/console'
import { getBootstrapRedirectPath } from '@/service/http-error'
import '@/service/console/server'

export const redirectForBootstrapError = (error: unknown) => {
  if (!(error instanceof ORPCError)) return
  const destination = getBootstrapRedirectPath(error.code)
  if (destination) redirect(destination)
}

export const serverUserProfileQueryOptions = () =>
  queryOptions<UserProfileWithMeta>({
    queryKey: consoleQuery.account.profile.get.queryKey(),
    queryFn: async () => {
      let responseHeaders: Headers | undefined
      const profile = await consoleClient.account.profile.get(undefined, {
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
          currentEnv: responseHeaders?.get('x-env') ?? null,
        },
      }
    },
    retry: false,
  })
