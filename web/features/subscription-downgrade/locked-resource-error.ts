import { ORPCError } from '@orpc/client'
import { isNotFoundError } from '@/service/http-error'

export function isQuotaLockedConsoleResource(error: unknown) {
  return (
    error instanceof ORPCError &&
    error.status === 403 &&
    (error.code === 'app_disabled' || error.code === 'agent_disabled')
  )
}

export function retryConsoleResourceDetail(failureCount: number, error: unknown) {
  return failureCount < 3 && !isNotFoundError(error) && !isQuotaLockedConsoleResource(error)
}
