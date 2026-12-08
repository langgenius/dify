'use client'

import type { LogExportKind } from './types'
import type { consoleClient } from '@/service/console'
import { useMutation, useQuery } from '@tanstack/react-query'
import { atom, useAtomValue, useSetAtom } from 'jotai'
import { useEffect, useRef } from 'react'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'

export const logExportResultsApi = consoleQuery.workspaces.current.logExports.results
export const logExportResultApi = logExportResultsApi.byExportKind.byTargetId.byTaskId

export type LogExportResultInput = Parameters<
  typeof consoleClient.workspaces.current.logExports.results.byExportKind.byTargetId.byTaskId.delete
>[0]
export type LogExportResultScope = LogExportResultInput['query']

export function logExportResultInput(
  kind: LogExportKind,
  targetId: string,
  taskId: string,
  query: LogExportResultScope,
): LogExportResultInput {
  return { params: { export_kind: kind, target_id: targetId, task_id: taskId }, query }
}

export const visibleLogExportProgressAtom = atom<ReadonlySet<string>>(new Set<string>())

// The Console layout already loads the profile. These consumers do not issue another request.
export function useLogExportResultScope() {
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const { data: profile } = useQuery({
    ...userProfileQueryOptions(),
    enabled: false,
    select: ({ profile }) => profile,
  })
  return { workspaceId, accountId: profile?.id, timezone: profile?.timezone || 'UTC' }
}

export function useLogExportProgressNotification({
  kind,
  targetId,
  taskId,
  open,
  terminal,
}: {
  kind: LogExportKind
  targetId: string
  taskId: string
  open: boolean
  terminal: boolean
}) {
  const { workspaceId, accountId } = useLogExportResultScope()
  const setVisible = useSetAtom(visibleLogExportProgressAtom)
  const consumedRef = useRef<string>(null)
  const { mutate: dismiss } = useMutation(
    logExportResultApi.delete.mutationOptions({ meta: { errorToast: false } }),
  )

  useEffect(() => {
    if (!open) return
    setVisible((tasks) => new Set(tasks).add(taskId))
    return () => {
      setVisible((tasks) => {
        const remaining = new Set(tasks)
        remaining.delete(taskId)
        return remaining
      })
    }
  }, [open, setVisible, taskId])

  useEffect(() => {
    if (!open || !terminal || !workspaceId || !accountId) return
    const identity = `${workspaceId}:${accountId}:${taskId}`
    if (consumedRef.current === identity) return
    consumedRef.current = identity
    // Only a confirmed terminal state actually shown in the progress dialog consumes it.
    // If this request fails, the result card remains available after closing the dialog.
    dismiss(
      logExportResultInput(kind, targetId, taskId, {
        workspace_id: workspaceId,
        account_id: accountId,
      }),
    )
  }, [accountId, dismiss, kind, open, targetId, taskId, terminal, workspaceId])
}
