import type { WorkflowRunNodeExecutionResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { NodeTracing } from '@/types/workflow'
import { replaceEqualDeep } from '@tanstack/react-query'
import { produce } from 'immer'
import { settleActiveTraces } from '@/utils/workflow-run-status'

export function mergeExternalRunTracing(
  previous: NodeTracing[] | undefined,
  executions: WorkflowRunNodeExecutionResponse[],
  runStatus?: string | null,
): NodeTracing[] {
  const byId = new Map(previous?.map((execution) => [execution.id, execution]))
  const tracing = replaceEqualDeep(
    previous,
    executions.map((execution) => ({ ...byId.get(execution.id), ...execution }) as NodeTracing),
  )
  // The run can be stopped while its Agent execution records a user-requested failure.
  return runStatus === 'stopped'
    ? produce(tracing, (draft) => settleActiveTraces(draft, true))
    : tracing
}
