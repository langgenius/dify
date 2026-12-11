import type { WorkflowRunNodeExecutionResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { NodeTracing } from '@/types/workflow'
import { replaceEqualDeep } from '@tanstack/react-query'

export function mergeExternalRunTracing(
  previous: NodeTracing[] | undefined,
  executions: WorkflowRunNodeExecutionResponse[],
): NodeTracing[] {
  const byId = new Map(previous?.map((execution) => [execution.id, execution]))
  return replaceEqualDeep(
    previous,
    executions.map((execution) => ({ ...byId.get(execution.id), ...execution }) as NodeTracing),
  )
}
