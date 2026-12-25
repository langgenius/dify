import type { NodeTracing } from '@/types/workflow'

export const isActiveRunStatus = (status: string | undefined) =>
  status === 'running' || status === 'paused' || status === 'stop_unconfirmed'

export function settleActiveTraces(tracing: NodeTracing[] | undefined, confirmed: boolean) {
  for (const trace of tracing ?? []) {
    if (
      isActiveRunStatus(trace.status) ||
      (confirmed &&
        trace.status === 'failed' &&
        (trace.error === 'User requested stop' || trace.error === 'Aborted: User requested stop'))
    )
      trace.status = confirmed ? 'stopped' : 'stop_unconfirmed'
    for (const group of trace.details ?? []) settleActiveTraces(group, confirmed)
  }
}
