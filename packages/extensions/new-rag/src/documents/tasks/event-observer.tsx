import type { RefObject } from 'react'
import type { ProcessingTaskEvent } from './events'
import { getHttpErrorStatus } from '@dify/web-sdk/console'
import { useAtomValueRawSync } from 'jotai'
import { useEffect, useLayoutEffect, useRef } from 'react'
import { taskVersionIsAfter } from '../model'
import { documentsKnowledgeSpaceIdAtom } from '../state/inputs'
import { streamProcessingTaskEvents } from './events'

const TASK_EVENT_RECONNECT_DELAY = 1000
const TASK_EVENT_MAX_RECONNECT_DELAY = 30000

function waitForTaskEventReconnect(signal: AbortSignal, delay: number) {
  if (signal.aborted) return Promise.resolve()
  return new Promise<void>((resolve) => {
    let settled = false
    const timeout = window.setTimeout(finish, delay)
    signal.addEventListener('abort', finish, { once: true })
    if (signal.aborted) finish()

    function finish() {
      if (settled) return
      settled = true
      window.clearTimeout(timeout)
      signal.removeEventListener('abort', finish)
      resolve()
    }
  })
}

type TaskEventCallbacks = {
  onEvent: (taskId: string, taskVersion: string, event: ProcessingTaskEvent) => boolean
  onLastEventIdChange: (taskId: string, eventId?: string) => void
  onPermissionDenied: (taskId: string, taskVersion: string) => void
}

async function observeTaskEvents({
  documentId,
  knowledgeSpaceId,
  latestTaskVersionRef,
  onEvent,
  onLastEventIdChange,
  onPermissionDenied,
  resumeEventIdRef,
  signal,
  streamTaskVersionRef,
  taskId,
}: TaskEventCallbacks & {
  documentId: string
  knowledgeSpaceId: string
  latestTaskVersionRef: RefObject<string>
  resumeEventIdRef: RefObject<string | undefined>
  signal: AbortSignal
  streamTaskVersionRef: RefObject<string>
  taskId: string
}) {
  let reconnectDelay = TASK_EVENT_RECONNECT_DELAY
  while (!signal.aborted) {
    if (taskVersionIsAfter(latestTaskVersionRef.current, streamTaskVersionRef.current))
      streamTaskVersionRef.current = latestTaskVersionRef.current
    try {
      for await (const event of streamProcessingTaskEvents({
        documentId,
        knowledgeSpaceId,
        lastEventId: resumeEventIdRef.current,
        signal,
        taskId,
      })) {
        if (signal.aborted) return
        resumeEventIdRef.current = event.id
        onLastEventIdChange(taskId, event.id)
        const acceptedTaskVersion = streamTaskVersionRef.current
        const eventTaskVersion =
          event.event === 'progress' ? event.data.updatedAt : acceptedTaskVersion
        const accepted = onEvent(taskId, eventTaskVersion, event)
        if (!accepted) {
          resumeEventIdRef.current = undefined
          onLastEventIdChange(taskId)
          streamTaskVersionRef.current = taskVersionIsAfter(
            latestTaskVersionRef.current,
            acceptedTaskVersion,
          )
            ? latestTaskVersionRef.current
            : acceptedTaskVersion
          break
        }
        streamTaskVersionRef.current = eventTaskVersion
        reconnectDelay = TASK_EVENT_RECONNECT_DELAY
        if (event.event === 'terminal') {
          resumeEventIdRef.current = undefined
          onLastEventIdChange(taskId)
          return
        }
      }
    } catch (error) {
      if (signal.aborted) return
      if (getHttpErrorStatus(error) === 403) {
        if (taskVersionIsAfter(latestTaskVersionRef.current, streamTaskVersionRef.current))
          streamTaskVersionRef.current = latestTaskVersionRef.current
        onPermissionDenied(taskId, streamTaskVersionRef.current)
        return
      }
    }
    await waitForTaskEventReconnect(signal, reconnectDelay)
    reconnectDelay = Math.min(reconnectDelay * 2, TASK_EVENT_MAX_RECONNECT_DELAY)
  }
}

export function TaskEventObserver({
  documentId,
  lastEventId,
  onEvent,
  onLastEventIdChange,
  onPermissionDenied,
  taskId,
  taskVersion,
}: TaskEventCallbacks & {
  documentId: string
  lastEventId?: string
  taskId: string
  taskVersion: string
}) {
  const knowledgeSpaceId = useAtomValueRawSync(documentsKnowledgeSpaceIdAtom)
  const resumeEventIdRef = useRef(lastEventId)
  useLayoutEffect(() => {
    resumeEventIdRef.current = lastEventId
  }, [lastEventId])
  const latestTaskVersionRef = useRef(taskVersion)
  const streamTaskVersionRef = useRef(taskVersion)
  useLayoutEffect(() => {
    if (taskVersionIsAfter(taskVersion, latestTaskVersionRef.current))
      latestTaskVersionRef.current = taskVersion
  }, [taskVersion])

  useEffect(() => {
    const controller = new AbortController()
    void observeTaskEvents({
      documentId,
      knowledgeSpaceId,
      latestTaskVersionRef,
      onEvent,
      onLastEventIdChange,
      onPermissionDenied,
      resumeEventIdRef,
      signal: controller.signal,
      streamTaskVersionRef,
      taskId,
    })
    return () => controller.abort()
  }, [documentId, knowledgeSpaceId, onEvent, onLastEventIdChange, onPermissionDenied, taskId])

  return null
}
