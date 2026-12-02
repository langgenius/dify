import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import { dehydrate } from '@tanstack/react-query'
import { cache } from 'react'
import { getQueryClient } from '@/app/get-query-client'
import { connection } from '@/next/server'
import { consoleQuery } from '@/service/console'
import 'server-only'

const SYSTEM_FEATURES_SERVER_CACHE_TTL_MS = 30_000

// System features are public, non-user-specific deployment config.
// Store only the resolved snapshot (never an in-flight Promise) so Cloudflare Workers
// isolate requests never share I/O handles across requests.
let cachedSystemFeatures:
  | {
      data: GetSystemFeaturesResponse
      expiresAt: number
    }
  | undefined

const getRequestQueryClient = cache(getQueryClient)

const systemFeaturesServerQueryOptions = () =>
  consoleQuery.systemFeatures.get.queryOptions({ staleTime: 'static' })

export const getOptionalSystemFeatures = async () => {
  await connection()
  const queryClient = getRequestQueryClient()
  const queryOptions = systemFeaturesServerQueryOptions()
  const queryState = queryClient.getQueryState(queryOptions.queryKey)

  if (queryState?.status === 'error' && queryState.data === undefined) return undefined

  const now = Date.now()
  if (cachedSystemFeatures && cachedSystemFeatures.expiresAt > now) {
    queryClient.setQueryData(queryOptions.queryKey, cachedSystemFeatures.data)
    return cachedSystemFeatures.data
  }

  const data = await queryClient.query(queryOptions).catch(() => undefined)
  if (data !== undefined) {
    cachedSystemFeatures = {
      data,
      expiresAt: Date.now() + SYSTEM_FEATURES_SERVER_CACHE_TTL_MS,
    }
  }
  return data
}

export const dehydrateSystemFeatures = () => dehydrate(getRequestQueryClient())
