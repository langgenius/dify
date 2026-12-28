import type { NavigateFunction } from 'react-router'
import { ORPCError } from '@orpc/client'
import { markErrorHandled } from '@/service/handled-error'

/**
 * Setup and init validation answer `already_setup` once Dify is installed, so the user goes to
 * sign in instead and the failure is not reported.
 */
export function leaveCompletedSetup(error: unknown, navigate: NavigateFunction) {
  if (!(error instanceof ORPCError) || error.status !== 403 || error.code !== 'already_setup')
    return false
  markErrorHandled(error)
  void navigate('/signin', { replace: true })
  return true
}
