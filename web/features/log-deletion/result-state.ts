import type { DeletionTarget } from './use-log-deletion'
import { atom, useSetAtom } from 'jotai'
import { useEffect, useEffectEvent, useMemo } from 'react'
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
  const view = visible ? 'visible' : 'hidden'
  const initialMetadata = useEffectEvent(() => ({ name, view }) as const)

  useEffect(() => {
    if (!taskId || !workspaceId || !accountId) return
    const task = { taskId, workspaceId, accountId, params, ...initialMetadata() }
    setTasks((tasks) => ({ ...tasks, [taskId]: task }))
    return () => {
      setTasks((tasks) =>
        tasks[taskId] ? { ...tasks, [taskId]: { ...tasks[taskId], view: 'closed' } } : tasks,
      )
    }
  }, [accountId, params, setTasks, taskId, workspaceId])

  // A late name or tab change must not re-register a task the result observer consumed.
  useEffect(() => {
    if (!taskId || !workspaceId || !accountId) return
    setTasks((tasks) => {
      const task = tasks[taskId]
      if (!task || (task.name === name && task.view === view)) return tasks
      return { ...tasks, [taskId]: { ...task, name, view } }
    })
  }, [accountId, name, setTasks, taskId, view, workspaceId])
}
