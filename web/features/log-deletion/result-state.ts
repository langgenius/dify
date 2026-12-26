import type { DeletionTarget } from './use-log-deletion'
import { atom, useSetAtom } from 'jotai'
import { useEffect, useMemo } from 'react'
import { useLogExportResultScope } from '@/features/log-export/result-state'

export type TrackedDeletion = {
  params: DeletionTarget
  name: string
  taskId: string
  workspaceId: string
  accountId: string
  view: 'visible' | 'hidden' | 'closed'
}

// Keep only the identifiers needed to resume polling after closing the dialog.
export const trackedDeletionsAtom = atom<Record<string, TrackedDeletion>>({})

export function useTrackDeletion(
  target: DeletionTarget,
  name: string,
  taskId: string | undefined,
  visible: boolean,
) {
  const { workspaceId, accountId } = useLogExportResultScope()
  const isAgent = 'agent_id' in target
  const id = isAgent ? target.agent_id : target.app_id
  const params = useMemo(() => (isAgent ? { agent_id: id } : { app_id: id }), [id, isAgent])
  const setTasks = useSetAtom(trackedDeletionsAtom)
  useEffect(() => {
    if (!taskId || !workspaceId || !accountId) return
    setTasks((tasks) => ({
      ...tasks,
      [taskId]: { taskId, workspaceId, accountId, name, params, view: 'hidden' },
    }))
    return () => {
      setTasks((tasks) =>
        tasks[taskId] ? { ...tasks, [taskId]: { ...tasks[taskId], view: 'closed' } } : tasks,
      )
    }
  }, [accountId, name, params, setTasks, taskId, workspaceId])

  const trackedId = accountId && workspaceId && taskId
  useEffect(() => {
    if (!trackedId) return
    setTasks((tasks) =>
      tasks[trackedId]
        ? { ...tasks, [trackedId]: { ...tasks[trackedId], view: visible ? 'visible' : 'hidden' } }
        : tasks,
    )
  }, [setTasks, trackedId, visible])
}
