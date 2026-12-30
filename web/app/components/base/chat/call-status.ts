import type { CallLogStatus } from '@dify/contracts/api/console/agent/types.gen'

export function isRunningCall(status: CallLogStatus) {
  return status === 'dispatching' || status === 'running'
}

export function isActiveCall(status: CallLogStatus) {
  return status === 'queued' || isRunningCall(status)
}
