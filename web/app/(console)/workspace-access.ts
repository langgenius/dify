import { ORPCError } from '@orpc/client'
import { cache } from 'react'
import { getQueryClient } from '@/app/get-query-client'
import {
  isWorkspaceUnavailable,
  WORKSPACE_UNAVAILABLE_PATH,
} from '@/features/account-profile/client'
import {
  redirectForBootstrapError,
  serverUserProfileQueryOptions,
} from '@/features/account-profile/server'
import { headers } from '@/next/headers'
import { redirect } from '@/next/navigation'
import { resolveServerConsoleApiUrl } from '@/service/console/server'

const CURRENT_PATHNAME_HEADER = 'x-dify-pathname'
const CURRENT_SEARCH_HEADER = 'x-dify-search'
const ACCOUNT_PROFILE_PATH = '/account/profile'
const AUTH_REFRESH_PATH = '/auth/refresh'

const getCurrentPath = async () => {
  const requestHeaders = await headers()
  const pathname = requestHeaders.get(CURRENT_PATHNAME_HEADER) || '/'
  const search = requestHeaders.get(CURRENT_SEARCH_HEADER) || ''
  return `${pathname}${search}`
}

const redirectToAuthRefresh = async () => {
  const currentPath = await getCurrentPath()
  redirect(`${AUTH_REFRESH_PATH}?redirect_url=${encodeURIComponent(currentPath)}`)
}

const handleProfileError = async (error: unknown) => {
  if (!(error instanceof ORPCError)) throw error

  redirectForBootstrapError(error)
  if (error.status === 401) await redirectToAuthRefresh()

  throw error
}

export const getConsoleBootstrap = cache(async () => {
  const queryClient = getQueryClient()
  const profile = resolveServerConsoleApiUrl(ACCOUNT_PROFILE_PATH)
    ? await queryClient.query(serverUserProfileQueryOptions()).catch(handleProfileError)
    : undefined
  return { profile, queryClient }
})

export async function requireServerConsoleWorkspace() {
  const bootstrap = await getConsoleBootstrap()
  if (bootstrap.profile && isWorkspaceUnavailable(bootstrap.profile.profile))
    redirect(WORKSPACE_UNAVAILABLE_PATH)
  return bootstrap
}
