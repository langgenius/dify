import { zQuotaDisabledResourceDetails } from '@dify/contracts/api/console/apps/zod.gen'
import { ORPCError } from '@orpc/client'
import { isNotFoundError } from '@/service/http-error'

type QuotaLockErrorCode = 'app_disabled' | 'agent_disabled'

export function isQuotaLockedConsoleResource(
  error: unknown,
): error is ORPCError<QuotaLockErrorCode, unknown> {
  return (
    error instanceof ORPCError &&
    error.status === 403 &&
    (error.code === 'app_disabled' || error.code === 'agent_disabled')
  )
}

export function getQuotaLockedConsoleResourceDetails(
  error: unknown,
  expectedCode: QuotaLockErrorCode,
  resourceId: string,
) {
  if (!isQuotaLockedConsoleResource(error) || error.code !== expectedCode) return undefined
  const { data } = error
  if (typeof data !== 'object' || data === null || !('details' in data)) return undefined

  const result = zQuotaDisabledResourceDetails.safeParse(data.details)
  if (!result.success || result.data.id.toLowerCase() !== resourceId.toLowerCase()) return undefined
  return result.data.name.trim() ? result.data : undefined
}

export function retryConsoleResourceDetail(failureCount: number, error: unknown) {
  return failureCount < 3 && !isNotFoundError(error) && !isQuotaLockedConsoleResource(error)
}
