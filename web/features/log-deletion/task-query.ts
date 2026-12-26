import type { LogDeletionTaskResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { DeletionTarget } from './use-log-deletion'
import { skipToken, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus, isTransientHttpError } from '@/service/http-error'
import { isDeletionActive } from './task-display'

export function lostDeletionAccess(error: unknown) {
  const status = getHttpErrorStatus(error)
  return status === 401 || status === 403 || status === 404
}

export function useDeletionTask(
  params: DeletionTarget,
  task: LogDeletionTaskResponse | string | undefined,
  mode: 'dialog' | 'background' | 'observe' = 'dialog',
) {
  const task_id = typeof task === 'string' ? task : task?.task_id
  // A recovered terminal result is already authoritative. Share it with the result
  // observer without a second status read or an extra polling window.
  const terminal = typeof task === 'object' && !isDeletionActive(task) ? task : undefined
  const background = mode === 'background'
  return useQuery({
    ...('agent_id' in params
      ? consoleQuery.agent.byAgentId.logDeletions.byTaskId.get.queryOptions({
          input: task_id ? { params: { ...params, task_id } } : skipToken,
        })
      : consoleQuery.apps.byAppId.logDeletions.byTaskId.get.queryOptions({
          input: task_id ? { params: { ...params, task_id } } : skipToken,
        })),
    initialData: terminal,
    enabled: mode !== 'observe' && !!task_id && !terminal,
    meta: { errorToast: false },
    staleTime: 0,
    retry: (failureCount, error) => failureCount < 1 && isTransientHttpError(error),
    refetchOnWindowFocus: false,
    refetchInterval: ({ state }) => {
      if (state.error) return background && !lostDeletionAccess(state.error) ? 15000 : false
      return state.data && isDeletionActive(state.data) ? (background ? 5000 : 1500) : false
    },
  })
}

export function useLatestDeletion(params: DeletionTarget, active: boolean) {
  return useQuery({
    ...('agent_id' in params
      ? consoleQuery.agent.byAgentId.logDeletions.latest.get.queryOptions({ input: { params } })
      : consoleQuery.apps.byAppId.logDeletions.latest.get.queryOptions({ input: { params } })),
    // Discover the task on the first visit to Delete. Its detail query keeps running on tab changes.
    enabled: active,
    staleTime: 'static',
    gcTime: 0,
    retry: false,
    meta: { errorToast: false },
  })
}
