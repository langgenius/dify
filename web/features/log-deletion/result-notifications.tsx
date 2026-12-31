import type { LogDeletionTaskResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { TrackedDeletion } from './result-state'
import { useQueryClient } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { isCurrentWorkspaceOwnerAtom } from '@/context/workspace-state'
import { useLogExportResultScope } from '@/features/log-export/result-state'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { trackedDeletionsAtom } from './result-state'
import { isDeletionActive, useDeletionCounts, useDeletionStatus } from './task-display'
import { lostDeletionAccess, useDeletionTask } from './task-query'

export default function LogDeletionNotifications() {
  const tasks = useAtomValue(trackedDeletionsAtom)
  const { workspaceId, accountId } = useLogExportResultScope()
  const owner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  if (!owner) return null
  return Object.values(tasks).map((task) =>
    task.workspaceId === workspaceId && task.accountId === accountId ? (
      <DeletionObserver key={task.taskId} tracked={task} />
    ) : null,
  )
}

function DeletionObserver({ tracked }: { tracked: TrackedDeletion }) {
  // The dialog already polls while mounted, including when Export is selected.
  const { data, error } = useDeletionTask(
    tracked.params,
    tracked.taskId,
    tracked.view === 'closed' ? 'background' : 'observe',
  )
  const setTasks = useSetAtom(trackedDeletionsAtom)
  const terminal = data && !isDeletionActive(data)
  const finished = terminal || lostDeletionAccess(error)
  useEffect(() => {
    if (!finished) return
    setTasks((tasks) => {
      const remaining = { ...tasks }
      delete remaining[tracked.taskId]
      return remaining
    })
  }, [finished, setTasks, tracked.taskId])

  return terminal && !error ? <DeletionResult task={data} tracked={tracked} /> : null
}

function DeletionResult({
  task,
  tracked,
}: {
  task: LogDeletionTaskResponse
  tracked: TrackedDeletion
}) {
  const client = useQueryClient()
  const { t } = useTranslation(['appLog'])
  const status = useDeletionStatus(task)
  const counts = useDeletionCounts(task)
  const deliveredRef = useRef(false)
  useEffect(() => {
    if (deliveredRef.current) return
    deliveredRef.current = true
    const { params, taskId, name, view } = tracked
    const app = consoleQuery.apps.byAppId
    const agent = consoleQuery.agent.byAgentId
    const keys =
      'agent_id' in params
        ? [
            agent.logs.get.key({ input: { params } }),
            agent.logDeletions.get.key({ input: { params } }),
          ]
        : [
            app.logDeletions.get.key({ input: { params } }),
            ...(task.filters.log_kind === 'workflow'
              ? [app.workflowAppLogs.get.key({ input: { params } })]
              : [
                  app.chatConversations.get.key({ input: { params } }),
                  app.completionConversations.get.key({ input: { params } }),
                ]),
          ]
    void invalidateQueryKeys(client, keys)
    if (view === 'visible') return
    const notify =
      task.status === 'failed'
        ? toast.error
        : task.status === 'canceled'
          ? toast.info
          : toast.success
    notify(
      t(($) => $['deletion.notificationTitle'], { name }),
      {
        id: taskId,
        description: [status, counts].join(' · '),
      },
    )
  }, [client, counts, status, t, task, tracked])

  return null
}
