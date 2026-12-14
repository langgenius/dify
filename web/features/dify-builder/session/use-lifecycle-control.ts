'use client'

import type { SessionControllerContext } from './controller-types'
import type { DifyBuilderLifecycleControl } from './state'
import { useSetAtom, useStore } from 'jotai'
import { useCallback } from 'react'
import { v4 as uuid4 } from 'uuid'
import { requestErrorStatus, UNEXPECTED_EOF_ERROR } from './errors'
import {
  difyBuilderActiveCommandAtom,
  difyBuilderLifecycleControlAtom,
  difyBuilderSessionBusyAtom,
  difyBuilderSessionLastErrorAtom,
  difyBuilderSessionViewAtom,
  difyBuilderTaskControlAtom,
  isUnknownFixControl,
} from './state'

export function useDifyBuilderLifecycleControl({
  t,
  abortRef,
  lifecycleAbortRef,
  getTraceBuffer,
  mutations,
  fetchSessionSnapshot,
  syncConversation,
  isolateClearedConversation,
  applySessionView,
  lifecycleError,
  refresh,
}: Pick<
  SessionControllerContext,
  | 't'
  | 'abortRef'
  | 'lifecycleAbortRef'
  | 'getTraceBuffer'
  | 'mutations'
  | 'fetchSessionSnapshot'
  | 'syncConversation'
  | 'isolateClearedConversation'
  | 'applySessionView'
  | 'lifecycleError'
> & {
  refresh: () => Promise<boolean>
}) {
  const store = useStore()

  const setActiveCommand = useSetAtom(difyBuilderActiveCommandAtom)

  const setView = useSetAtom(difyBuilderSessionViewAtom)

  const setLastError = useSetAtom(difyBuilderSessionLastErrorAtom)

  const setIsBusy = useSetAtom(difyBuilderSessionBusyAtom)

  const submitConversationControl = useCallback(
    async ({
      operation,
      sessionId,
      body,
      previousControl,
      escapeFix,
    }: {
      operation: 'clear' | 'abandon'
      sessionId: string
      body: { base_version: number; expected_task_id: string; client_action_id: string }
      previousControl: DifyBuilderLifecycleControl | null
      escapeFix: boolean
    }) => {
      const controller = new AbortController()
      lifecycleAbortRef.current = controller
      setLastError('')
      let control = {
        operation,
        phase: 'pending' as const,
        sessionId,
        clientActionId: body.client_action_id,
        baseVersion: body.base_version,
        expectedTaskId: body.expected_task_id,
      }
      store.set(difyBuilderLifecycleControlAtom, control)
      let posted = false
      try {
        if (escapeFix) {
          const fresh = await fetchSessionSnapshot(sessionId, controller.signal)
          if (
            controller.signal.aborted ||
            fresh.session_id !== sessionId ||
            fresh.conversation_cleared
          )
            throw new Error(UNEXPECTED_EOF_ERROR)
          body.base_version = fresh.version
          body.expected_task_id = fresh.task_id ?? ''
          control = {
            ...control,
            baseVersion: fresh.version,
            expectedTaskId: body.expected_task_id,
          }
          store.set(difyBuilderLifecycleControlAtom, control)
        }
        getTraceBuffer().append({ dir: 'out', kind: `conversation_${operation}`, payload: body })
        posted = true
        const receipt = await mutations.controlSessionConversation(
          sessionId,
          operation,
          body,
          controller.signal,
        )
        if (
          controller.signal.aborted ||
          store.get(difyBuilderSessionViewAtom)?.session_id !== sessionId
        )
          return false
        getTraceBuffer().append({
          dir: 'in',
          kind: `conversation_${operation}_ack`,
          payload: receipt,
        })
        if (
          receipt.session_id !== sessionId ||
          receipt.last_command_id !== body.client_action_id ||
          (body.expected_task_id && receipt.task_id !== body.expected_task_id) ||
          receipt.conversation_cleared !== (operation === 'clear')
        ) {
          store.set(difyBuilderLifecycleControlAtom, { ...control, phase: 'unknown' })
          setLastError(t(($) => $['taskControl.unknown']))
          return false
        }
        if (receipt.conversation_cleared) {
          setView((current) =>
            current
              ? {
                  ...current,
                  version: receipt.version,
                  last_command_id: receipt.last_command_id,
                  conversation_cleared: true,
                  lifecycle_settlement: receipt.settlement,
                  task_status: receipt.task_status,
                }
              : null,
          )
          isolateClearedConversation()
        }
        if (operation === 'abandon') {
          abortRef.current?.abort()
          abortRef.current = null
          setIsBusy(false)
          setActiveCommand(null)
        }
        if (receipt.settlement !== 'settled') {
          store.set(difyBuilderLifecycleControlAtom, { ...control, phase: 'unknown' })
          setLastError(t(($) => $['taskControl.unknown']))
          return false
        }
        if (operation === 'abandon') {
          const snapshot = await fetchSessionSnapshot(sessionId, controller.signal)
          if (controller.signal.aborted) return false
          applySessionView(snapshot)
          if (
            !(await syncConversation(sessionId, snapshot.conversation_last_seq, controller, true))
          )
            throw new Error(UNEXPECTED_EOF_ERROR)
        }
        store.set(difyBuilderLifecycleControlAtom, null)
        return true
      } catch (error) {
        await lifecycleError(operation, error, controller)
        const status = requestErrorStatus(error)
        if (
          escapeFix &&
          !controller.signal.aborted &&
          (!posted || (status && status >= 400 && status < 500))
        )
          store.set(difyBuilderLifecycleControlAtom, previousControl)
        return false
      } finally {
        if (lifecycleAbortRef.current === controller) lifecycleAbortRef.current = null
      }
    },
    [
      applySessionView,
      fetchSessionSnapshot,
      isolateClearedConversation,
      lifecycleError,
      mutations,
      setActiveCommand,
      setIsBusy,
      setLastError,
      setView,
      store,
      syncConversation,
      t,
      lifecycleAbortRef,
      getTraceBuffer,
      abortRef,
    ],
  )

  const controlConversation = useCallback(
    async (operation: 'clear' | 'abandon') => {
      const view = store.get(difyBuilderSessionViewAtom)
      const previousControl = store.get(difyBuilderLifecycleControlAtom)
      const escapeFix = operation === 'clear' && isUnknownFixControl(previousControl)
      if (
        !view ||
        (operation === 'clear' && store.get(difyBuilderSessionBusyAtom) && !escapeFix) ||
        store.get(difyBuilderTaskControlAtom) ||
        (previousControl && !escapeFix)
      )
        return false
      return await submitConversationControl({
        operation,
        sessionId: view.session_id,
        body: {
          base_version: view.version,
          expected_task_id: view.task_id ?? '',
          client_action_id: uuid4(),
        },
        previousControl,
        escapeFix,
      })
    },
    [store, submitConversationControl],
  )

  const retryLifecycleControl = useCallback(async () => {
    const control = store.get(difyBuilderLifecycleControlAtom)
    if (!control || control.phase !== 'unknown' || store.get(difyBuilderSessionBusyAtom))
      return false
    await refresh()
    const remaining = store.get(difyBuilderLifecycleControlAtom)
    if (!remaining || remaining.phase !== 'unknown') return true
    if (remaining.operation !== 'clear' && remaining.operation !== 'abandon') return false
    const view = store.get(difyBuilderSessionViewAtom)
    if (
      !view ||
      view.session_id !== remaining.sessionId ||
      view.conversation_cleared ||
      view.last_command_id === remaining.clientActionId ||
      view.version > remaining.baseVersion
    )
      return false
    return await submitConversationControl({
      operation: remaining.operation,
      sessionId: remaining.sessionId,
      body: {
        base_version: remaining.baseVersion,
        expected_task_id: remaining.expectedTaskId ?? '',
        client_action_id: remaining.clientActionId,
      },
      previousControl: remaining,
      escapeFix: false,
    })
  }, [refresh, store, submitConversationControl])

  const clearConversation = useCallback(() => controlConversation('clear'), [controlConversation])

  const abandonTask = useCallback(() => controlConversation('abandon'), [controlConversation])

  return { clearConversation, abandonTask, retryLifecycleControl }
}
