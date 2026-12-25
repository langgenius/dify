import type { Dispatch, RefObject, SetStateAction } from 'react'
import type { FeedbackType } from '@/app/components/base/chat/chat/type'
import type { WorkflowProcess } from '@/app/components/base/chat/types'
import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { reportRequestError } from '@/app/query-error-toast'
import {
  captureAppAccessScope,
  hasAppAccessError,
  isAppAccessError,
  isAppAccessScopeCurrent,
} from '@/features/app-access-error/state'
import {
  AppSourceType,
  stopChatMessageResponding,
  stopWorkflowMessage,
  updateFeedback,
} from '@/service/share'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'

type Notify = (payload: { type: 'error'; message: string }) => void

type RunControlState = {
  currentTaskId: string | null
  isStopping: boolean
}

type RunControlAction =
  | { type: 'reset' }
  | { type: 'setCurrentTaskId'; value: SetStateAction<string | null> }
  | { type: 'setIsStopping'; value: SetStateAction<boolean> }

type UseResultRunStateOptions = {
  appId?: string
  appSourceType: AppSourceType
  controlStopResponding?: number
  isWorkflow: boolean
  notify: Notify
  onRunControlChange?: (
    control: { onStop: () => Promise<void> | void; isStopping: boolean } | null,
  ) => void
}

export type ResultRunStateController = {
  abortControllerRef: RefObject<AbortController | null>
  clearMoreLikeThis: () => void
  completionRes: string
  controlClearMoreLikeThis: number
  currentTaskId: string | null
  feedback: FeedbackType
  getCompletionRes: () => string
  getWorkflowProcessData: () => WorkflowProcess | undefined
  handleFeedback: (feedback: FeedbackType) => Promise<void>
  handleStop: () => Promise<void>
  isResponding: boolean
  isStopping: boolean
  messageId: string | null
  prepareForNewRun: () => void
  resetRunState: () => void
  setCompletionRes: (res: string) => void
  setCurrentTaskId: Dispatch<SetStateAction<string | null>>
  setIsStopping: Dispatch<SetStateAction<boolean>>
  setMessageId: Dispatch<SetStateAction<string | null>>
  setRespondingFalse: () => void
  setRespondingTrue: () => void
  setWorkflowProcessData: (data: WorkflowProcess | undefined) => void
  workflowProcessData: WorkflowProcess | undefined
}

const runControlReducer = (state: RunControlState, action: RunControlAction): RunControlState => {
  switch (action.type) {
    case 'reset':
      return {
        currentTaskId: null,
        isStopping: false,
      }
    case 'setCurrentTaskId':
      return {
        ...state,
        currentTaskId:
          typeof action.value === 'function' ? action.value(state.currentTaskId) : action.value,
      }
    case 'setIsStopping':
      return {
        ...state,
        isStopping:
          typeof action.value === 'function' ? action.value(state.isStopping) : action.value,
      }
  }
}

export const useResultRun = ({
  appId,
  appSourceType,
  controlStopResponding,
  isWorkflow,
  notify,
  onRunControlChange,
}: UseResultRunStateOptions): ResultRunStateController => {
  const [isResponding, setIsResponding] = useState(false)
  const [prevControlStopResponding, setPrevControlStopResponding] = useState(controlStopResponding)
  if (prevControlStopResponding !== controlStopResponding) {
    setPrevControlStopResponding(controlStopResponding)
    if (controlStopResponding) setIsResponding(false)
  }
  const setRespondingTrue = useCallback(() => setIsResponding(true), [])
  const setRespondingFalse = useCallback(() => setIsResponding(false), [])
  const [completionResState, setCompletionResState] = useState<string>('')
  const completionResRef = useRef<string>('')
  const [workflowProcessDataState, setWorkflowProcessDataState] = useState<WorkflowProcess>()
  const workflowProcessDataRef = useRef<WorkflowProcess | undefined>(undefined)
  const [messageId, setMessageId] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<FeedbackType>({
    rating: null,
  })
  const [controlClearMoreLikeThis, setControlClearMoreLikeThis] = useState(0)
  const abortControllerRef = useRef<AbortController | null>(null)
  const runGenerationRef = useRef(0)
  const [{ currentTaskId, isStopping }, dispatchRunControl] = useReducer(runControlReducer, {
    currentTaskId: null,
    isStopping: false,
  })

  const setCurrentTaskId = useCallback<Dispatch<SetStateAction<string | null>>>((value) => {
    dispatchRunControl({
      type: 'setCurrentTaskId',
      value,
    })
  }, [])

  const setIsStopping = useCallback<Dispatch<SetStateAction<boolean>>>((value) => {
    dispatchRunControl({
      type: 'setIsStopping',
      value,
    })
  }, [])

  const setCompletionRes = useCallback((res: string) => {
    completionResRef.current = res
    setCompletionResState(res)
  }, [])

  const getCompletionRes = useCallback(() => completionResRef.current, [])

  const setWorkflowProcessData = useCallback((data: WorkflowProcess | undefined) => {
    workflowProcessDataRef.current = data
    setWorkflowProcessDataState(data)
  }, [])

  const getWorkflowProcessData = useCallback(() => workflowProcessDataRef.current, [])

  const resetRunState = useCallback(() => {
    runGenerationRef.current += 1
    dispatchRunControl({ type: 'reset' })
    abortControllerRef.current = null
    onRunControlChange?.(null)
  }, [onRunControlChange])

  const prepareForNewRun = useCallback(() => {
    setMessageId(null)
    setFeedback({ rating: null })
    setCompletionRes('')
    setWorkflowProcessData(undefined)
    resetRunState()
  }, [resetRunState, setCompletionRes, setWorkflowProcessData])

  const handleFeedback = useCallback(
    async (nextFeedback: FeedbackType) => {
      if (!messageId) return
      try {
        await updateFeedback(
          {
            messageId,
            body: {
              rating: nextFeedback.rating,
              content: nextFeedback.content,
            },
          },
          appSourceType,
          appId,
        )
      } catch (error) {
        reportRequestError(error)
        throw error
      }
      setFeedback(nextFeedback)
    },
    [appId, appSourceType, messageId],
  )

  const handleStop = useCallback(async () => {
    if (!currentTaskId || isStopping) return

    const runGeneration = runGenerationRef.current
    const appAccessScope = appSourceType === AppSourceType.webApp ? captureAppAccessScope() : null
    const isCurrentRequest = () =>
      runGeneration === runGenerationRef.current &&
      isAppAccessScopeCurrent(appAccessScope) &&
      !hasAppAccessError(appAccessScope)
    if (!isCurrentRequest()) return

    const abortController = abortControllerRef.current
    setIsStopping(true)
    return await runWithCleanup(
      async () => {
        try {
          if (isWorkflow)
            await stopWorkflowMessage(appId!, currentTaskId, appSourceType, appId || '')
          else await stopChatMessageResponding(appId!, currentTaskId, appSourceType, appId || '')

          if (isCurrentRequest()) abortController?.abort()
        } catch (error) {
          if (!isCurrentRequest() || isAppAccessError(error)) return

          const message = getErrorMessage(error) ?? String(error)
          notify({ type: 'error', message })
        }
      },
      () => {
        if (isCurrentRequest()) setIsStopping(false)
      },
    )
  }, [appId, appSourceType, currentTaskId, isStopping, isWorkflow, notify, setIsStopping])

  const clearMoreLikeThis = useCallback(() => {
    setControlClearMoreLikeThis(Date.now())
  }, [])

  useEffect(
    () => () => {
      runGenerationRef.current += 1
    },
    [],
  )

  useEffect(() => {
    const abortCurrentRequest = () => {
      abortControllerRef.current?.abort()
    }

    if (controlStopResponding) {
      abortCurrentRequest()
      resetRunState()
    }

    return abortCurrentRequest
  }, [controlStopResponding, resetRunState])

  useEffect(() => {
    if (!onRunControlChange) return

    if (isResponding && currentTaskId) {
      onRunControlChange({
        onStop: handleStop,
        isStopping,
      })
      return
    }

    onRunControlChange(null)
  }, [currentTaskId, handleStop, isResponding, isStopping, onRunControlChange])

  return {
    abortControllerRef,
    clearMoreLikeThis,
    completionRes: completionResState,
    controlClearMoreLikeThis,
    currentTaskId,
    feedback,
    getCompletionRes,
    getWorkflowProcessData,
    handleFeedback,
    handleStop,
    isResponding,
    isStopping,
    messageId,
    prepareForNewRun,
    resetRunState,
    setCompletionRes,
    setCurrentTaskId,
    setIsStopping,
    setMessageId,
    setRespondingFalse,
    setRespondingTrue,
    setWorkflowProcessData,
    workflowProcessData: workflowProcessDataState,
  }
}
