import type { SuggestedQuestionsResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { HumanInputFormSubmitData } from '@/app/components/base/chat/chat/answer/human-input-content/type'
import type { InputForm } from '@/app/components/base/chat/chat/type'
import type { ChatItem, ChatItemInTree } from '@/app/components/base/chat/types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { WorkflowRunCallbacks } from '@/app/components/workflow/hooks-store/store'
import type { Inputs, ModerationConfig } from '@/models/debug'
import type { StreamCallbacks } from '@/service/event-stream'
import type {
  AgentLogResponse,
  ReasoningChunkResponse,
  WorkflowFinishedResponse,
} from '@/types/workflow'
import { useQueryClient } from '@tanstack/react-query'
import { uniqBy } from 'es-toolkit/compat'
import { delay } from 'es-toolkit/promise'
import { produce, setAutoFreeze } from 'immer'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useStoreApi } from 'reactflow'
import {
  updateFilledHumanInputForm,
  updateHumanInputFormTimeout,
  updatePendingHumanInputForm,
} from '@/app/components/base/chat/chat/answer/human-input-content/form-state'
import { getProcessedInputs, processOpeningStatement } from '@/app/components/base/chat/chat/utils'
import { settleChatflow, useChatflowStop } from '@/app/components/base/chat/use-chatflow-stop'
import { getThreadMessages } from '@/app/components/base/chat/utils'
import { upsertWorkflowToolActivity } from '@/app/components/base/chat/workflow-agent-tool-activity'
import {
  getProcessedFiles,
  getProcessedFilesFromResponse,
} from '@/app/components/base/file-uploader/utils'
import { mergeExternalRunTracing } from '@/app/components/workflow-app/hooks/external-run-tracing'
import { CUSTOM_NODE } from '@/app/components/workflow/constants'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { isExternalWaitOnly } from '@/app/components/workflow/nodes/agent-v2/execution'
import {
  finishNodeTrace,
  pauseHumanInputTrace,
  startNodeTrace,
} from '@/app/components/workflow/run/utils/update-tracing'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleClient } from '@/service/console'
import { abortStoppedStream, isStreamAbortError, streamEvents } from '@/service/event-stream'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { submitHumanInputForm } from '@/service/workflow'
import { workflowRunEventsRequest } from '@/service/workflow-events'
import { lastRunQueryKey } from '@/service/workflow-queries'
import { TransferMethod } from '@/types/app'
import { DEFAULT_ITER_TIMES, DEFAULT_LOOP_TIMES } from '../../constants'
import { useHooksStore } from '../../hooks-store/store'
import { useSetWorkflowVarsWithValue } from '../../hooks/use-set-workflow-vars-with-value'
import { useWorkflowRun } from '../../hooks/use-workflow-run'
import {
  needsCallConfirmation,
  recordAgentTraceLog,
  useWorkflowAgentLog,
} from '../../hooks/use-workflow-run-event/use-workflow-agent-log'
import { useWorkflowFinished } from '../../hooks/use-workflow-run-event/use-workflow-finished'
import { useWorkflowStore } from '../../store/workflow'
import { BlockEnum, NodeRunningStatus, WorkflowRunningStatus } from '../../types'

const previewAnswerRetries = 20

async function readCompletedPreviewAnswer(
  appId: string,
  messageId: string,
  runId: string,
  expectsAnswer: boolean,
  signal: AbortSignal,
) {
  let wasPaused = false
  for (let attempt = 0; attempt <= previewAnswerRetries; attempt++) {
    signal.throwIfAborted()
    const message = await consoleClient.apps.byAppId.messages.byMessageId.get(
      { params: { app_id: appId, message_id: messageId } },
      { signal },
    )
    if (message.workflow_run_id !== runId) break

    // A terminal workflow can still have a paused message or its initial empty message.
    if (message.status === 'paused') wasPaused = true
    else if (message.status !== 'normal') break
    else if (wasPaused || !expectsAnswer || message.answer || attempt === previewAnswerRetries)
      return message.answer

    if (attempt < previewAnswerRetries) await delay(1500, { signal })
  }
  throw new Error('The completed preview reply is unavailable')
}

type SendCallback = {
  onGetSuggestedQuestions?: (
    responseItemId: string,
    onCancel: (cancel: () => void) => void,
  ) => Promise<SuggestedQuestionsResponse>
}

function hasPendingCalls(item: ChatItem) {
  return item.workflowProcess?.tracing.some((trace) =>
    trace.subagentCalls?.some(needsCallConfirmation),
  )
}

export const useChat = (
  config: any,
  formSettings?: {
    inputs: Inputs
    inputsForm: InputForm[]
  },
  prevChatTree?: ChatItemInTree[],
  stopChat?: (taskId: string) => void | Promise<unknown>,
  retireDebugWorkspaces?: () => void,
) => {
  const { t } = useTranslation(['appDebug', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const { handleRun } = useWorkflowRun()
  const { handleWorkflowStopped, handleWorkflowFinished } = useWorkflowFinished()
  const { handleWorkflowAgentLog } = useWorkflowAgentLog()
  const hasStopRespondedRef = useRef(false)
  const { requestStop, awaitTerminalFrame, cancelReplay, completeOriginal, retire } =
    useChatflowStop()
  const activeResponseRef = useRef<ChatItem | null>(null)
  const workflowStore = useWorkflowStore()
  const conversationIdRef = useRef('')
  const taskIdRef = useRef('')
  const [isResponding, setIsResponding] = useState(false)
  const isRespondingRef = useRef(false)
  const workflowEventsAbortControllerRef = useRef<AbortController | null>(null)
  const externalAnswerAbortControllerRef = useRef<AbortController | null>(null)
  const resource = useAtomValue(editorResourceAtom)
  const canRun = useHooksStore((s) => s.accessControl.canRun)
  const queryClient = useQueryClient()
  const { fetchInspectVars } = useSetWorkflowVarsWithValue()
  const refreshedStopRef = useRef<string | undefined>(undefined)
  const refreshPreview = useCallback(
    (runId?: string) => {
      // Either stream may be the only one to finish. Refresh the stopped run just once.
      if (hasStopRespondedRef.current && runId) {
        if (refreshedStopRef.current === runId) return
        refreshedStopRef.current = runId
      }
      void fetchInspectVars({})
      void invalidateQueryKeys(queryClient, [lastRunQueryKey(resource)])
    },
    [fetchInspectVars, queryClient, resource],
  )
  const [suggestedQuestions, setSuggestedQuestions] = useState<string[]>([])
  const cancelSuggestedQuestionsRef = useRef<(() => void) | null>(null)
  const retireDebugWorkspacesRef = useRef(retireDebugWorkspaces)
  const { setIterTimes, setLoopTimes } = workflowStore.getState()
  const store = useStoreApi()

  const handleResponding = useCallback((isResponding: boolean) => {
    setIsResponding(isResponding)
    isRespondingRef.current = isResponding
  }, [])

  const [chatTree, setChatTree] = useState<ChatItemInTree[]>(prevChatTree || [])
  const chatTreeRef = useRef<ChatItemInTree[]>(chatTree)
  const [targetMessageId, setTargetMessageId] = useState<string>()
  const threadMessages = useMemo(
    () => getThreadMessages(chatTree, targetMessageId),
    [chatTree, targetMessageId],
  )

  const getIntroduction = useCallback(
    (str: string) => {
      return processOpeningStatement(
        str,
        formSettings?.inputs || {},
        formSettings?.inputsForm || [],
      )
    },
    [formSettings?.inputs, formSettings?.inputsForm],
  )

  const processedOpeningContent = config?.opening_statement
    ? getIntroduction(config.opening_statement)
    : undefined
  const processedSuggestionsKey = config?.suggested_questions
    ? JSON.stringify(config.suggested_questions.map((q: string) => getIntroduction(q)))
    : undefined

  const openingStatementItem = useMemo<ChatItemInTree | null>(() => {
    if (!processedOpeningContent) return null
    return {
      id: 'opening-statement',
      content: processedOpeningContent,
      isAnswer: true,
      isOpeningStatement: true,
      suggestedQuestions: processedSuggestionsKey
        ? (JSON.parse(processedSuggestionsKey) as string[])
        : undefined,
    }
  }, [processedOpeningContent, processedSuggestionsKey])

  const threadOpener = useMemo(
    () => threadMessages.find((item) => item.isOpeningStatement) ?? null,
    [threadMessages],
  )

  const mergedOpeningItem = useMemo<ChatItemInTree | null>(() => {
    if (!threadOpener || !openingStatementItem) return null
    return {
      ...threadOpener,
      content: openingStatementItem.content,
      suggestedQuestions: openingStatementItem.suggestedQuestions,
    }
  }, [threadOpener, openingStatementItem])

  /** Final chat list that will be rendered */
  const chatList = useMemo(() => {
    const ret = [...threadMessages]
    if (openingStatementItem) {
      const index = threadMessages.findIndex((item) => item.isOpeningStatement)
      if (index > -1 && mergedOpeningItem) ret[index] = mergedOpeningItem
      else if (index === -1) ret.unshift(openingStatementItem)
    }
    return ret
  }, [threadMessages, openingStatementItem, mergedOpeningItem])

  useEffect(() => {
    setAutoFreeze(false)
    return () => {
      setAutoFreeze(true)
    }
  }, [])

  useEffect(() => {
    retireDebugWorkspacesRef.current = retireDebugWorkspaces
  }, [retireDebugWorkspaces])

  // Closing the panel unmounts this hook and ends the editor's debugging. A page
  // refresh loses the Conversation id, so the server retires the editor's whole
  // debug set on this app rather than only the id this mount knows about.
  useEffect(() => {
    return () => {
      externalAnswerAbortControllerRef.current?.abort()
      retireDebugWorkspacesRef.current?.()
    }
  }, [])

  /** Find the target node by bfs and then operate on it */
  const produceChatTreeNode = useCallback(
    (targetId: string, operation: (node: ChatItemInTree) => void) => {
      return produce(chatTreeRef.current, (draft) => {
        const queue: ChatItemInTree[] = [...draft]
        while (queue.length > 0) {
          const current = queue.shift()!
          if (current.id === targetId) {
            operation(current)
            break
          }
          if (current.children) queue.push(...current.children)
        }
      })
    },
    [],
  )

  type UpdateChatTreeNode = {
    (id: string, fields: Partial<ChatItemInTree>): void
    (id: string, update: (node: ChatItemInTree) => void): void
  }

  const updateChatTreeNode: UpdateChatTreeNode = useCallback(
    (id: string, fieldsOrUpdate: Partial<ChatItemInTree> | ((node: ChatItemInTree) => void)) => {
      const nextState = produceChatTreeNode(id, (node) => {
        if (typeof fieldsOrUpdate === 'function') {
          fieldsOrUpdate(node)
        } else {
          Object.keys(fieldsOrUpdate).forEach((key) => {
            ;(node as any)[key] = (fieldsOrUpdate as any)[key]
          })
        }
      })
      setChatTree(nextState)
      chatTreeRef.current = nextState
    },
    [produceChatTreeNode],
  )

  // Both streams can still publish after the answer has stopped responding.
  // Keep the active stream and an already open log on the same immutable snapshot.
  const updateStoppedPreview = useCallback(
    (messageId: string, runId: string, event?: AgentLogResponse | WorkflowFinishedResponse) => {
      if (event && 'workflow_run_id' in event && event.workflow_run_id !== runId) return
      const active = activeResponseRef.current
      const message =
        active ??
        getThreadMessages(chatTreeRef.current, messageId).find((item) => item.id === messageId)
      if (
        message?.id !== messageId ||
        message.workflow_run_id !== runId ||
        !message.workflowProcess
      )
        return
      const next = produce(message, (item) => {
        const data = event?.data
        if (data && 'node_execution_id' in data)
          recordAgentTraceLog(item.workflowProcess?.tracing, data)
        else settleChatflow(item, data)
      })
      const workflowProcess = next.workflowProcess
      if (workflowProcess === message.workflowProcess) return message
      updateChatTreeNode(messageId, { workflowProcess })
      if (active) active.workflowProcess = workflowProcess
      const { messageLogItem, setMessageLogItem } = workflowStore.getState()
      if (messageLogItem?.id === messageId && messageLogItem.workflow_run_id === runId)
        setMessageLogItem(next)
      return next
    },
    [updateChatTreeNode, workflowStore],
  )

  const finishStoppedPreview = useCallback(
    (messageId: string, runId: string, event: WorkflowFinishedResponse) => {
      const message = updateStoppedPreview(messageId, runId, event)
      // A new subscription would only repeat the parent. An already open one
      // may still have call snapshots in flight before its own terminal frame.
      if (message) cancelReplay(hasPendingCalls(message))
    },
    [cancelReplay, updateStoppedPreview],
  )

  const handleStop = useCallback(() => {
    const taskId = taskIdRef.current
    const response = activeResponseRef.current ?? chatList.at(-1)
    const running = response?.workflowProcess?.status === WorkflowRunningStatus.Running
    if (hasStopRespondedRef.current) return
    const stopLocally = () => {
      hasStopRespondedRef.current = true
      taskIdRef.current = ''
      handleResponding(false)
      const runId = response?.workflow_run_id
      if (response && running && runId) {
        updateStoppedPreview(response.id, runId)
        handleWorkflowStopped(false)
      } else if (!taskId && !response?.workflow_run_id) {
        // The preview transport may exist before the server allocates a task.
        handleWorkflowStopped(true)
      }
      setIterTimes(DEFAULT_ITER_TIMES)
      setLoopTimes(DEFAULT_LOOP_TIMES)
      cancelSuggestedQuestionsRef.current?.()
      if (running && taskId && stopChat && runId) {
        const replayCall: StreamCallbacks['onAgentLog'] = (event) => {
          const { data } = event
          if (data.metadata?.type !== 'agent_call') return
          if (
            'workflow_run_id' in event
              ? event.workflow_run_id !== runId
              : event.task_id !== taskId && event.task_id !== runId
          )
            return
          // Agent logs may only carry a task ID. The replay is scoped to runId,
          // and may only refresh calls already seen on this exact attempt.
          const trace = response.workflowProcess?.tracing.find(
            (node) => (node.node_execution_id ?? node.id) === data.node_execution_id,
          )
          if (!trace?.subagentCalls?.some((call) => call.call_id === data.data.call_id)) return
          updateStoppedPreview(response.id, runId, event)
          if (workflowStore.getState().workflowRunningData?.result.id === runId)
            handleWorkflowAgentLog(event)
        }
        awaitTerminalFrame(
          workflowEventsAbortControllerRef.current,
          runId,
          false,
          (event) => {
            if (workflowStore.getState().workflowRunningData?.result.id === event.workflow_run_id)
              handleWorkflowFinished(event)
            updateStoppedPreview(response.id, runId, event)
            refreshPreview(runId)
          },
          hasPendingCalls(response) ? replayCall : undefined,
        )
      } else abortStoppedStream(workflowEventsAbortControllerRef.current)
      externalAnswerAbortControllerRef.current?.abort()
    }
    if (stopChat && taskId && running) {
      // The mutation reports failures. Keep the stop button and stream on rejection.
      void requestStop(stopChat, taskId).then((accepted) => {
        if (accepted && taskIdRef.current === taskId) stopLocally()
      })
      return
    }
    if (stopChat && taskId) void Promise.resolve(stopChat(taskId)).catch(() => {})
    stopLocally()
  }, [
    awaitTerminalFrame,
    requestStop,
    refreshPreview,
    chatList,
    handleResponding,
    handleWorkflowStopped,
    handleWorkflowFinished,
    handleWorkflowAgentLog,
    workflowStore,
    setIterTimes,
    setLoopTimes,
    stopChat,
    updateStoppedPreview,
  ])

  const handleRestart = useCallback(() => {
    handleStop()
    if (isRespondingRef.current) handleWorkflowStopped(false)
    retire()
    hasStopRespondedRef.current = true
    handleResponding(false)
    abortStoppedStream(workflowEventsAbortControllerRef.current)
    externalAnswerAbortControllerRef.current?.abort()
    activeResponseRef.current = null
    retireDebugWorkspacesRef.current?.()
    conversationIdRef.current = ''
    taskIdRef.current = ''
    setIterTimes(DEFAULT_ITER_TIMES)
    setLoopTimes(DEFAULT_LOOP_TIMES)
    setChatTree([])
    setSuggestedQuestions([])
  }, [handleStop, retire, handleResponding, handleWorkflowStopped, setIterTimes, setLoopTimes])

  const updateCurrentQAOnTree = useCallback(
    ({
      parentId,
      responseItem,
      placeholderQuestionId,
      questionItem,
    }: {
      parentId?: string
      responseItem: ChatItem
      placeholderQuestionId: string
      questionItem: ChatItem
    }) => {
      let nextState: ChatItemInTree[]
      const currentQA = { ...questionItem, children: [{ ...responseItem, children: [] }] }
      if (
        !parentId &&
        !chatTree.some((item) => [placeholderQuestionId, questionItem.id].includes(item.id))
      ) {
        // QA whose parent is not provided is considered as a first message of the conversation,
        // and it should be a root node of the chat tree
        nextState = produce(chatTree, (draft) => {
          draft.push(currentQA)
        })
      } else {
        // find the target QA in the tree and update it; if not found, insert it to its parent node
        nextState = produceChatTreeNode(parentId!, (parentNode) => {
          const questionNodeIndex = parentNode.children!.findIndex((item) =>
            [placeholderQuestionId, questionItem.id].includes(item.id),
          )
          if (questionNodeIndex === -1) parentNode.children!.push(currentQA)
          else parentNode.children![questionNodeIndex] = currentQA
        })
      }
      setChatTree(nextState)
      chatTreeRef.current = nextState
    },
    [chatTree, produceChatTreeNode],
  )

  const moderation: ModerationConfig | undefined = config?.sensitive_word_avoidance
  const outputModerationEnabled =
    moderation?.enabled === true && moderation.config?.outputs_config?.enabled !== false

  const handleSend = useCallback(
    (
      params: {
        query: string
        files?: FileEntity[]
        parent_message_id?: string
        [key: string]: any
      },
      { onGetSuggestedQuestions }: SendCallback,
    ) => {
      if (canRun === false) return false

      if (isRespondingRef.current) {
        toast.info(t(($) => $['errorMessage.waitForResponse'], { ns: 'appDebug' }))
        return false
      }

      retire()
      hasStopRespondedRef.current = false
      taskIdRef.current = ''
      // Abort previous handleResume SSE connection if any
      if (workflowEventsAbortControllerRef.current) workflowEventsAbortControllerRef.current.abort()
      externalAnswerAbortControllerRef.current?.abort()
      const externalAnswerController = new AbortController()
      externalAnswerAbortControllerRef.current = externalAnswerController

      const parentMessage = threadMessages.find((item) => item.id === params.parent_message_id)

      const placeholderQuestionId = `question-${Date.now()}`
      const questionItem = {
        id: placeholderQuestionId,
        content: params.query,
        isAnswer: false,
        message_files: params.files,
        parentMessageId: params.parent_message_id,
      }

      const placeholderAnswerId = `answer-placeholder-${Date.now()}`
      const placeholderAnswerItem = {
        id: placeholderAnswerId,
        content: '',
        isAnswer: true,
        parentMessageId: questionItem.id,
        siblingIndex: parentMessage?.children?.length ?? chatTree.length,
      }

      setTargetMessageId(parentMessage?.id)
      updateCurrentQAOnTree({
        parentId: params.parent_message_id,
        responseItem: placeholderAnswerItem,
        placeholderQuestionId,
        questionItem,
      })

      // answer
      const responseItem: ChatItem = {
        id: placeholderAnswerId,
        content: '',
        agent_thoughts: [],
        message_files: [],
        isAnswer: true,
        parentMessageId: questionItem.id,
        siblingIndex: parentMessage?.children?.length ?? chatTree.length,
        humanInputFormDataList: [],
        humanInputFilledFormDataList: [],
      }
      activeResponseRef.current = responseItem

      handleResponding(true)

      const { files, inputs, ...restParams } = params
      const bodyParams = {
        files: getProcessedFiles(files || []),
        inputs: getProcessedInputs(inputs || {}, formSettings?.inputsForm || []),
        ...restParams,
      }
      if (bodyParams?.files?.length) {
        bodyParams.files = bodyParams.files.map((item) => {
          if (item.transfer_method === TransferMethod.local_file) {
            return {
              ...item,
              url: '',
            }
          }
          return item
        })
      }

      let hasSetResponseId = false
      let completedExternalRun: { id: string; expectsAnswer: boolean } | undefined

      const onNodeStarted: NonNullable<StreamCallbacks['onNodeStarted']> = ({ data }) => {
        startNodeTrace(responseItem.workflowProcess!.tracing, data)
        updateCurrentQAOnTree({
          placeholderQuestionId,
          questionItem,
          responseItem,
          parentId: params.parent_message_id,
        })
      }

      const onNodeFinished: NonNullable<StreamCallbacks['onNodeFinished']> = ({ data }) => {
        if (finishNodeTrace(responseItem.workflowProcess!.tracing, data)) {
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        }
      }

      const callbacks: WorkflowRunCallbacks = {
        getAbortController: (abortController) => {
          workflowEventsAbortControllerRef.current = abortController
        },
        onData: (
          message: string,
          isFirstMessage: boolean,
          { conversationId: newConversationId, messageId, taskId }: any,
        ) => {
          if (hasStopRespondedRef.current) return
          responseItem.content = responseItem.content + message

          if (messageId && !hasSetResponseId) {
            questionItem.id = `question-${messageId}`
            responseItem.id = messageId
            responseItem.parentMessageId = questionItem.id
            hasSetResponseId = true
          }

          if (isFirstMessage && newConversationId) conversationIdRef.current = newConversationId

          if (taskId) taskIdRef.current = taskId
          if (messageId) responseItem.id = messageId

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onReasoning: ({ data: reasoningData }: ReasoningChunkResponse) => {
          const { reasoning, node_id, is_final } = reasoningData
          const reasoningContent =
            responseItem.reasoningContent || (responseItem.reasoningContent = {})
          const key = node_id || '_'
          if (reasoning) reasoningContent[key] = (reasoningContent[key] || '') + reasoning
          if (is_final) responseItem.reasoningFinished = true

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        async onCompleted(hasError?: boolean, errorMessage?: string) {
          if (activeResponseRef.current !== responseItem) return
          if (hasStopRespondedRef.current) completeOriginal()
          if (!hasError && completedExternalRun && resource.kind === 'app') {
            const { signal } = externalAnswerController
            if (signal.aborted) return
            try {
              const answer = await readCompletedPreviewAnswer(
                resource.appId,
                responseItem.id,
                completedExternalRun.id,
                completedExternalRun.expectsAnswer,
                signal,
              )
              if (signal.aborted) return
              responseItem.content = answer
              updateChatTreeNode(responseItem.id, { content: answer })
            } catch (error) {
              if (signal.aborted) return
              if (!responseItem.content) {
                hasError = true
                errorMessage = describeRequestError(
                  error,
                  t(($) => $['api.actionFailed'], { ns: 'common' }),
                )
              }
            }
          }
          const { workflowRunningData } = workflowStore.getState()
          handleResponding(false)
          if (workflowRunningData?.result.status !== WorkflowRunningStatus.Paused) {
            refreshPreview(responseItem.workflow_run_id)

            if (hasError) {
              if (
                responseItem.workflowProcess?.status === WorkflowRunningStatus.Stopped ||
                (hasStopRespondedRef.current && isStreamAbortError(errorMessage))
              )
                return
              if (errorMessage) {
                responseItem.content = errorMessage
                responseItem.isError = true
                updateCurrentQAOnTree({
                  placeholderQuestionId,
                  questionItem,
                  responseItem,
                  parentId: params.parent_message_id,
                })
              }
              return
            }

            if (
              config?.suggested_questions_after_answer?.enabled &&
              !hasStopRespondedRef.current &&
              onGetSuggestedQuestions
            ) {
              try {
                const { data } = await onGetSuggestedQuestions(
                  responseItem.id,
                  (cancel) => (cancelSuggestedQuestionsRef.current = cancel),
                )
                setSuggestedQuestions(data)
              } catch {
                setSuggestedQuestions([])
              }
            }
          }
        },
        onMessageEnd: (messageEnd) => {
          responseItem.citation = messageEnd.metadata?.retriever_resources || []
          const processedFilesFromResponse = getProcessedFilesFromResponse(messageEnd.files || [])
          responseItem.allFiles = uniqBy(
            [...(responseItem.allFiles || []), ...(processedFilesFromResponse || [])],
            'id',
          )

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onMessageReplace: (messageReplace) => {
          responseItem.content = messageReplace.answer
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onError() {
          handleResponding(false)
        },
        onWorkflowStarted: ({ workflow_run_id, task_id, conversation_id, message_id }) => {
          // If there are no streaming messages, we still need to set the conversation_id to avoid create a new conversation when regeneration in chat-flow.
          if (conversation_id) {
            conversationIdRef.current = conversation_id
          }
          if (message_id && !hasSetResponseId) {
            questionItem.id = `question-${message_id}`
            responseItem.id = message_id
            responseItem.parentMessageId = questionItem.id
            hasSetResponseId = true
          }

          taskIdRef.current = task_id
          responseItem.workflow_run_id = workflow_run_id
          if (responseItem.workflowProcess && responseItem.workflowProcess.tracing.length > 0) {
            handleResponding(true)
            responseItem.workflowProcess = {
              ...responseItem.workflowProcess,
              status: WorkflowRunningStatus.Running,
              error: undefined,
            }
          } else {
            responseItem.workflowProcess = {
              status: WorkflowRunningStatus.Running,
              tracing: [],
            }
          }
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onWorkflowFinished: (event) => {
          const { data, workflow_run_id } = event
          if (activeResponseRef.current !== responseItem) return
          if (workflow_run_id && workflow_run_id !== responseItem.workflow_run_id) return
          if (hasStopRespondedRef.current && responseItem.workflow_run_id) {
            finishStoppedPreview(responseItem.id, responseItem.workflow_run_id, event)
            return
          }
          cancelReplay()
          settleChatflow(responseItem, data)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onExternalWorkflowSnapshot: (run, executions) => {
          if (externalAnswerController.signal.aborted) return
          const pauseReasons = responseItem.workflowProcess?.pauseReasons
          const reachedHumanInput = executions.some(
            (execution) =>
              execution.status === NodeRunningStatus.Paused &&
              execution.node_type === BlockEnum.HumanInput,
          )
          // The event stream supplies pause reasons even when the execution snapshot lacks invocation metadata.
          const keepPauseReasons =
            run.status === WorkflowRunningStatus.Paused &&
            !(reachedHumanInput && isExternalWaitOnly(pauseReasons))
          responseItem.workflowProcess = {
            ...responseItem.workflowProcess!,
            status: run.status as WorkflowRunningStatus,
            error: run.error ?? undefined,
            pauseReasons: keepPauseReasons ? pauseReasons : undefined,
            tracing: mergeExternalRunTracing(responseItem.workflowProcess?.tracing, executions),
          }
          const succeeded = run.status === 'succeeded' || run.status === 'partial-succeeded'
          let snapshotAnswer: string | undefined
          if (run.outputs && typeof run.outputs === 'object' && !Array.isArray(run.outputs)) {
            const values = Object.values(run.outputs)
            if (values.length === 1 && typeof values[0] === 'string') snapshotAnswer = values[0]
            else if (succeeded && 'answer' in run.outputs && typeof run.outputs.answer === 'string')
              snapshotAnswer = run.outputs.answer
          }
          if (outputModerationEnabled) {
            if (succeeded && hasSetResponseId && resource.kind === 'app')
              completedExternalRun = { id: run.id, expectsAnswer: Boolean(snapshotAnswer) }
          } else if (snapshotAnswer !== undefined) {
            responseItem.content = snapshotAnswer
          }
          handleResponding(
            Boolean(completedExternalRun) || run.status === 'paused' || run.status === 'running',
          )
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onIterationStart: onNodeStarted,
        onIterationFinish: onNodeFinished,
        onLoopStart: onNodeStarted,
        onLoopFinish: onNodeFinished,
        onNodeStarted,
        onNodeRetry: ({ data }) => {
          responseItem.workflowProcess!.tracing.push(data)

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onNodeFinished,
        onAgentLog: (event) => {
          if (activeResponseRef.current !== responseItem) return
          if ('workflow_run_id' in event && event.workflow_run_id !== responseItem.workflow_run_id)
            return
          const { data } = event
          if (
            hasStopRespondedRef.current &&
            responseItem.workflow_run_id &&
            data.metadata?.type === 'agent_call'
          ) {
            updateStoppedPreview(responseItem.id, responseItem.workflow_run_id, event)
            return
          }
          upsertWorkflowToolActivity(responseItem, data)
          recordAgentTraceLog(responseItem.workflowProcess?.tracing, data)

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onHumanInputRequired: ({ data }) => {
          updatePendingHumanInputForm(responseItem, data)
          pauseHumanInputTrace(responseItem.workflowProcess!.tracing, data)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onHumanInputFormFilled: ({ data }) => {
          updateFilledHumanInputForm(responseItem, data)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onHumanInputFormTimeout: ({ data }) => {
          updateHumanInputFormTimeout(responseItem, data)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onWorkflowPaused: ({ data }) => {
          responseItem.workflowProcess = {
            ...responseItem.workflowProcess!,
            status: WorkflowRunningStatus.Paused,
            pauseReasons: data.reasons,
          }
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
      }
      handleRun(bodyParams, callbacks, { signal: externalAnswerController.signal })
    },
    [
      canRun,
      threadMessages,
      chatTree.length,
      updateCurrentQAOnTree,
      updateChatTreeNode,
      updateStoppedPreview,
      handleResponding,
      cancelReplay,
      retire,
      formSettings?.inputsForm,
      handleRun,
      t,
      workflowStore,
      completeOriginal,
      finishStoppedPreview,
      refreshPreview,
      config?.suggested_questions_after_answer?.enabled,
      outputModerationEnabled,
      resource,
      describeRequestError,
    ],
  )

  const handleSubmitHumanInputForm = async (
    formToken: string,
    formData: HumanInputFormSubmitData,
  ) => {
    const form = threadMessages
      .flatMap((item) => item.humanInputFormDataList ?? [])
      .find((item) => item.form_token === formToken)
    try {
      await submitHumanInputForm(formToken, formData, form?.form_version)
    } catch (error) {
      reportRequestError(error)
      throw error
    }
  }

  const getHumanInputNodeData = (nodeID: string) => {
    const { getNodes } = store.getState()
    const nodes = getNodes().filter((node) => node.type === CUSTOM_NODE)
    const node = nodes.find((n) => n.id === nodeID)
    return node
  }

  const handleResume = useCallback(
    (messageId: string, workflowRunId: string, { onGetSuggestedQuestions }: SendCallback) => {
      const onNodeStarted: NonNullable<StreamCallbacks['onNodeStarted']> = ({ data }) => {
        updateChatTreeNode(messageId, (responseItem) => {
          if (responseItem.workflowProcess)
            startNodeTrace(responseItem.workflowProcess.tracing, data)
        })
      }

      const onNodeFinished: NonNullable<StreamCallbacks['onNodeFinished']> = ({ data }) => {
        updateChatTreeNode(messageId, (responseItem) => {
          if (responseItem.workflowProcess)
            finishNodeTrace(responseItem.workflowProcess.tracing, data)
        })
      }

      // Re-subscribe to workflow events for the specific message
      retire()
      activeResponseRef.current = null
      let resumedRunId = workflowRunId
      const otherOptions: StreamCallbacks = {
        getAbortController: (abortController) => {
          workflowEventsAbortControllerRef.current = abortController
        },
        onData: (
          message: string,
          _isFirstMessage: boolean,
          { conversationId: newConversationId, messageId: msgId, taskId },
        ) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (hasStopRespondedRef.current) return
            responseItem.content = responseItem.content + message
            if (msgId) responseItem.id = msgId
          })

          if (newConversationId) conversationIdRef.current = newConversationId

          if (taskId) taskIdRef.current = taskId
        },
        onReasoning: ({ data: reasoningData }: ReasoningChunkResponse) => {
          const { message_id, reasoning, node_id, is_final } = reasoningData
          updateChatTreeNode(message_id, (responseItem) => {
            const reasoningContent =
              responseItem.reasoningContent || (responseItem.reasoningContent = {})
            const key = node_id || '_'
            if (reasoning) reasoningContent[key] = (reasoningContent[key] || '') + reasoning
            if (is_final) responseItem.reasoningFinished = true
          })
        },

        async onCompleted(hasError?: boolean) {
          if (activeResponseRef.current) return
          if (hasStopRespondedRef.current) completeOriginal()
          const { workflowRunningData } = workflowStore.getState()
          handleResponding(false)

          if (workflowRunningData?.result.status !== WorkflowRunningStatus.Paused) {
            refreshPreview(resumedRunId)

            if (hasError) return

            if (
              config?.suggested_questions_after_answer?.enabled &&
              !hasStopRespondedRef.current &&
              onGetSuggestedQuestions
            ) {
              try {
                const { data } = await onGetSuggestedQuestions(
                  messageId,
                  (cancel) => (cancelSuggestedQuestionsRef.current = cancel),
                )
                setSuggestedQuestions(data)
              } catch {
                setSuggestedQuestions([])
              }
            }
          }
        },
        onMessageEnd: (messageEnd) => {
          updateChatTreeNode(messageId, (responseItem) => {
            responseItem.citation = messageEnd.metadata?.retriever_resources || []
            const processedFilesFromResponse = getProcessedFilesFromResponse(messageEnd.files || [])
            responseItem.allFiles = uniqBy(
              [...(responseItem.allFiles || []), ...(processedFilesFromResponse || [])],
              'id',
            )
          })
        },
        onMessageReplace: (messageReplace) => {
          updateChatTreeNode(messageId, (responseItem) => {
            responseItem.content = messageReplace.answer
          })
        },
        onError() {
          handleResponding(false)
        },
        onWorkflowStarted: ({ workflow_run_id, task_id }) => {
          resumedRunId = workflow_run_id
          handleResponding(true)
          hasStopRespondedRef.current = false
          updateChatTreeNode(messageId, (responseItem) => {
            taskIdRef.current = task_id
            responseItem.workflow_run_id = workflow_run_id
            if (responseItem.workflowProcess && responseItem.workflowProcess.tracing.length > 0) {
              responseItem.workflowProcess = {
                ...responseItem.workflowProcess,
                status: WorkflowRunningStatus.Running,
                error: undefined,
              }
            } else {
              responseItem.workflowProcess = {
                status: WorkflowRunningStatus.Running,
                tracing: [],
              }
            }
          })
        },
        onWorkflowFinished: (event) => {
          if (
            activeResponseRef.current ||
            (event.workflow_run_id && event.workflow_run_id !== resumedRunId)
          )
            return
          if (hasStopRespondedRef.current) {
            finishStoppedPreview(messageId, resumedRunId, event)
            return
          }
          cancelReplay()
          updateChatTreeNode(messageId, (responseItem) => {
            settleChatflow(responseItem, event.data)
          })
        },
        onIterationStart: onNodeStarted,
        onIterationFinish: onNodeFinished,
        onNodeStarted,
        onNodeFinished,
        onLoopStart: onNodeStarted,
        onLoopFinish: onNodeFinished,
        onHumanInputRequired: ({ data: humanInputRequiredData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            updatePendingHumanInputForm(responseItem, humanInputRequiredData)
            if (responseItem.workflowProcess)
              pauseHumanInputTrace(responseItem.workflowProcess.tracing, humanInputRequiredData)
          })
        },
        onHumanInputFormFilled: ({ data: humanInputFilledFormData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            updateFilledHumanInputForm(responseItem, humanInputFilledFormData)
          })
        },
        onHumanInputFormTimeout: ({ data: humanInputFormTimeoutData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            updateHumanInputFormTimeout(responseItem, humanInputFormTimeoutData)
          })
        },
        onWorkflowPaused: ({ data }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            responseItem.workflowProcess = {
              ...responseItem.workflowProcess!,
              status: WorkflowRunningStatus.Paused,
              pauseReasons: data.reasons,
            }
          })
        },
        onAgentLog: (event) => {
          if (
            activeResponseRef.current ||
            ('workflow_run_id' in event && event.workflow_run_id !== resumedRunId)
          )
            return
          const { data } = event
          if (hasStopRespondedRef.current && data.metadata?.type === 'agent_call') {
            updateStoppedPreview(messageId, resumedRunId, event)
            return
          }
          updateChatTreeNode(messageId, (responseItem) => {
            upsertWorkflowToolActivity(responseItem, data)
            if (responseItem.workflowProcess)
              recordAgentTraceLog(responseItem.workflowProcess.tracing, data)
          })
        },
      }

      if (workflowEventsAbortControllerRef.current) workflowEventsAbortControllerRef.current.abort()

      streamEvents(workflowRunEventsRequest(workflowRunId), otherOptions)
    },
    [
      updateChatTreeNode,
      updateStoppedPreview,
      handleResponding,
      cancelReplay,
      retire,
      workflowStore,
      completeOriginal,
      finishStoppedPreview,
      refreshPreview,
      config?.suggested_questions_after_answer,
    ],
  )

  const handleSwitchSibling = useCallback(
    (siblingMessageId: string, callbacks: SendCallback) => {
      setTargetMessageId(siblingMessageId)

      // Helper to find message in tree
      const findMessageInTree = (
        nodes: ChatItemInTree[],
        targetId: string,
      ): ChatItemInTree | undefined => {
        for (const node of nodes) {
          if (node.id === targetId) return node
          if (node.children) {
            const found = findMessageInTree(node.children, targetId)
            if (found) return found
          }
        }
        return undefined
      }

      const targetMessage = findMessageInTree(chatTreeRef.current, siblingMessageId)
      if (
        targetMessage?.workflow_run_id &&
        targetMessage.humanInputFormDataList &&
        targetMessage.humanInputFormDataList.length > 0
      ) {
        handleResume(targetMessage.id, targetMessage.workflow_run_id, callbacks)
      }
    },
    [handleResume],
  )

  return {
    conversationId: conversationIdRef.current,
    chatList,
    setTargetMessageId,
    handleSwitchSibling,
    handleSend,
    handleStop,
    handleRestart,
    handleResume,
    handleSubmitHumanInputForm,
    getHumanInputNodeData,
    isResponding,
    suggestedQuestions,
  }
}
