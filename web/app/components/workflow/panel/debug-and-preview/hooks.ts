import type { SuggestedQuestionsResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { HumanInputFormSubmitData } from '@/app/components/base/chat/chat/answer/human-input-content/type'
import type { InputForm } from '@/app/components/base/chat/chat/type'
import type { ChatItem, ChatItemInTree } from '@/app/components/base/chat/types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { Inputs, ModerationConfig } from '@/models/debug'
import type { StreamCallbacks } from '@/service/event-stream'
import type { ReasoningChunkResponse } from '@/types/workflow'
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
import { getThreadMessages } from '@/app/components/base/chat/utils'
import {
  isWorkflowAgentToolLog,
  upsertWorkflowToolActivity,
} from '@/app/components/base/chat/workflow-agent-tool-activity'
import {
  getProcessedFiles,
  getProcessedFilesFromResponse,
} from '@/app/components/base/file-uploader/utils'
import { mergeExternalRunTracing } from '@/app/components/workflow-app/hooks/external-run-tracing'
import { CUSTOM_NODE } from '@/app/components/workflow/constants'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { isExternalAgentWaiting } from '@/app/components/workflow/nodes/agent-v2/execution'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleClient } from '@/service/console'
import { streamEvents } from '@/service/event-stream'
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
import { agentLogItemFromStream } from '../../hooks/use-workflow-run-event/use-workflow-agent-log'
import { useWorkflowStore } from '../../store/workflow'
import { NodeRunningStatus, WorkflowRunningStatus } from '../../types'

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
export const useChat = (
  config: any,
  formSettings?: {
    inputs: Inputs
    inputsForm: InputForm[]
  },
  prevChatTree?: ChatItemInTree[],
  stopChat?: (taskId: string) => void,
  retireDebugWorkspaces?: () => void,
) => {
  const { t } = useTranslation(['appDebug', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const { handleRun } = useWorkflowRun()
  const hasStopRespondedRef = useRef(false)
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
  const invalidAllLastRun = useCallback(
    () => invalidateQueryKeys(queryClient, [lastRunQueryKey(resource)]),
    [queryClient, resource],
  )
  const { fetchInspectVars } = useSetWorkflowVarsWithValue()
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

  const handleStop = useCallback(() => {
    hasStopRespondedRef.current = true
    handleResponding(false)
    if (stopChat && taskIdRef.current) stopChat(taskIdRef.current)
    setIterTimes(DEFAULT_ITER_TIMES)
    setLoopTimes(DEFAULT_LOOP_TIMES)
    cancelSuggestedQuestionsRef.current?.()
    if (workflowEventsAbortControllerRef.current) workflowEventsAbortControllerRef.current.abort()
    externalAnswerAbortControllerRef.current?.abort()
  }, [handleResponding, setIterTimes, setLoopTimes, stopChat])

  const handleRestart = useCallback(() => {
    handleStop()
    retireDebugWorkspacesRef.current?.()
    conversationIdRef.current = ''
    taskIdRef.current = ''
    setIterTimes(DEFAULT_ITER_TIMES)
    setLoopTimes(DEFAULT_LOOP_TIMES)
    setChatTree([])
    setSuggestedQuestions([])
  }, [handleStop, setIterTimes, setLoopTimes])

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

      handleRun(bodyParams, {
        getAbortController: (abortController) => {
          workflowEventsAbortControllerRef.current = abortController
        },
        onData: (
          message: string,
          isFirstMessage: boolean,
          { conversationId: newConversationId, messageId, taskId }: any,
        ) => {
          responseItem.content = responseItem.content + message

          if (messageId && !hasSetResponseId) {
            questionItem.id = `question-${messageId}`
            responseItem.id = messageId
            responseItem.parentMessageId = questionItem.id
            hasSetResponseId = true
          }

          if (isFirstMessage && newConversationId) conversationIdRef.current = newConversationId

          taskIdRef.current = taskId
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
            fetchInspectVars({})
            invalidAllLastRun()

            if (hasError) {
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

          if (responseItem.workflowProcess && responseItem.workflowProcess.tracing.length > 0) {
            handleResponding(true)
            responseItem.workflowProcess = {
              ...responseItem.workflowProcess,
              status: WorkflowRunningStatus.Running,
              error: undefined,
            }
          } else {
            taskIdRef.current = task_id
            responseItem.workflow_run_id = workflow_run_id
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
        onWorkflowFinished: ({ data }) => {
          responseItem.workflowProcess = {
            ...responseItem.workflowProcess!,
            status: data.status as WorkflowRunningStatus,
            error: data.error,
            pauseReasons: undefined,
          }
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onExternalWorkflowSnapshot: (run, executions) => {
          if (externalAnswerController.signal.aborted) return
          responseItem.workflowProcess = {
            ...responseItem.workflowProcess!,
            status: run.status as WorkflowRunningStatus,
            error: run.error ?? undefined,
            pauseReasons:
              run.status === 'paused' && executions.some(isExternalAgentWaiting)
                ? responseItem.workflowProcess?.pauseReasons
                : undefined,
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
        onIterationStart: ({ data }) => {
          responseItem.workflowProcess!.tracing.push({
            ...data,
            status: NodeRunningStatus.Running,
          })
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onIterationFinish: ({ data }) => {
          const currentTracingIndex = responseItem.workflowProcess!.tracing.findIndex(
            (item) => item.id === data.id,
          )
          if (currentTracingIndex > -1) {
            responseItem.workflowProcess!.tracing[currentTracingIndex] = {
              ...responseItem.workflowProcess!.tracing[currentTracingIndex],
              ...data,
            }
            updateCurrentQAOnTree({
              placeholderQuestionId,
              questionItem,
              responseItem,
              parentId: params.parent_message_id,
            })
          }
        },
        onLoopStart: ({ data }) => {
          responseItem.workflowProcess!.tracing.push({
            ...data,
            status: NodeRunningStatus.Running,
          })
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onLoopFinish: ({ data }) => {
          const currentTracingIndex = responseItem.workflowProcess!.tracing.findIndex(
            (item) => item.id === data.id,
          )
          if (currentTracingIndex > -1) {
            responseItem.workflowProcess!.tracing[currentTracingIndex] = {
              ...responseItem.workflowProcess!.tracing[currentTracingIndex],
              ...data,
            }
            updateCurrentQAOnTree({
              placeholderQuestionId,
              questionItem,
              responseItem,
              parentId: params.parent_message_id,
            })
          }
        },
        onNodeStarted: ({ data }) => {
          const currentIndex = responseItem.workflowProcess!.tracing.findIndex(
            (item) => item.node_id === data.node_id,
          )
          if (currentIndex > -1) {
            responseItem.workflowProcess!.tracing[currentIndex] = {
              ...data,
              status: NodeRunningStatus.Running,
            }
          } else {
            responseItem.workflowProcess!.tracing.push({
              ...data,
              status: NodeRunningStatus.Running,
            })
          }
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onNodeRetry: ({ data }) => {
          responseItem.workflowProcess!.tracing.push(data)

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onNodeFinished: ({ data }) => {
          const currentTracingIndex = responseItem.workflowProcess!.tracing.findIndex(
            (item) => item.id === data.id,
          )
          if (currentTracingIndex > -1) {
            responseItem.workflowProcess!.tracing[currentTracingIndex] = {
              ...responseItem.workflowProcess!.tracing[currentTracingIndex],
              ...data,
            }
            updateCurrentQAOnTree({
              placeholderQuestionId,
              questionItem,
              responseItem,
              parentId: params.parent_message_id,
            })
          }
        },
        onAgentLog: ({ data }) => {
          upsertWorkflowToolActivity(responseItem, data)
          if (!isWorkflowAgentToolLog(data)) {
            const item = agentLogItemFromStream(data)
            const currentNodeIndex = responseItem.workflowProcess!.tracing.findIndex(
              (tracing) => tracing.node_id === item.node_id,
            )
            if (currentNodeIndex > -1) {
              const current = responseItem.workflowProcess!.tracing[currentNodeIndex]!

              if (current.execution_metadata) {
                if (current.execution_metadata.agent_log) {
                  const currentLogIndex = current.execution_metadata.agent_log.findIndex(
                    (log) => log.message_id === item.message_id,
                  )
                  if (currentLogIndex > -1) {
                    current.execution_metadata.agent_log[currentLogIndex] = {
                      ...current.execution_metadata.agent_log[currentLogIndex],
                      ...item,
                    }
                  } else {
                    current.execution_metadata.agent_log.push(item)
                  }
                } else {
                  current.execution_metadata.agent_log = [item]
                }
              } else {
                current.execution_metadata = {
                  agent_log: [item],
                } as any
              }

              responseItem.workflowProcess!.tracing[currentNodeIndex] = {
                ...current,
              }
            }
          }

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: params.parent_message_id,
          })
        },
        onHumanInputRequired: ({ data }) => {
          updatePendingHumanInputForm(responseItem, data)
          const currentTracingIndex = responseItem.workflowProcess!.tracing.findIndex(
            (item) => item.node_id === data.node_id,
          )
          if (currentTracingIndex > -1)
            responseItem.workflowProcess!.tracing[currentTracingIndex]!.status =
              NodeRunningStatus.Paused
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
      })
    },
    [
      canRun,
      threadMessages,
      chatTree.length,
      updateCurrentQAOnTree,
      updateChatTreeNode,
      handleResponding,
      formSettings?.inputsForm,
      handleRun,
      t,
      workflowStore,
      fetchInspectVars,
      invalidAllLastRun,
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
      // Re-subscribe to workflow events for the specific message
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
          const { workflowRunningData } = workflowStore.getState()
          handleResponding(false)

          if (workflowRunningData?.result.status !== WorkflowRunningStatus.Paused) {
            fetchInspectVars({})
            invalidAllLastRun()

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
          handleResponding(true)
          hasStopRespondedRef.current = false
          updateChatTreeNode(messageId, (responseItem) => {
            if (responseItem.workflowProcess && responseItem.workflowProcess.tracing.length > 0) {
              responseItem.workflowProcess = {
                ...responseItem.workflowProcess,
                status: WorkflowRunningStatus.Running,
                error: undefined,
              }
            } else {
              taskIdRef.current = task_id
              responseItem.workflow_run_id = workflow_run_id
              responseItem.workflowProcess = {
                status: WorkflowRunningStatus.Running,
                tracing: [],
              }
            }
          })
        },
        onWorkflowFinished: ({ data: workflowFinishedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (responseItem.workflowProcess) {
              responseItem.workflowProcess = {
                ...responseItem.workflowProcess,
                status: workflowFinishedData.status as WorkflowRunningStatus,
                error: workflowFinishedData.error,
              }
            }
          })
        },
        onIterationStart: ({ data: iterationStartedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess) return
            if (!responseItem.workflowProcess.tracing) responseItem.workflowProcess.tracing = []
            responseItem.workflowProcess.tracing.push({
              ...iterationStartedData,
              status: WorkflowRunningStatus.Running,
            })
          })
        },
        onIterationFinish: ({ data: iterationFinishedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess?.tracing) return
            const tracing = responseItem.workflowProcess.tracing
            const iterationIndex = tracing.findIndex(
              (item) =>
                item.node_id === iterationFinishedData.node_id &&
                (item.execution_metadata?.parallel_id ===
                  iterationFinishedData.execution_metadata?.parallel_id ||
                  item.parallel_id === iterationFinishedData.execution_metadata?.parallel_id),
            )
            if (iterationIndex > -1) {
              tracing[iterationIndex] = {
                ...tracing[iterationIndex],
                ...iterationFinishedData,
                status: WorkflowRunningStatus.Succeeded,
              }
            }
          })
        },
        onNodeStarted: ({ data: nodeStartedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess) return
            if (!responseItem.workflowProcess.tracing) responseItem.workflowProcess.tracing = []

            const currentIndex = responseItem.workflowProcess.tracing.findIndex(
              (item) => item.node_id === nodeStartedData.node_id,
            )
            if (currentIndex > -1) {
              responseItem.workflowProcess.tracing[currentIndex] = {
                ...nodeStartedData,
                status: NodeRunningStatus.Running,
              }
            } else {
              if (nodeStartedData.iteration_id) return

              responseItem.workflowProcess.tracing.push({
                ...nodeStartedData,
                status: WorkflowRunningStatus.Running,
              })
            }
          })
        },
        onNodeFinished: ({ data: nodeFinishedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess?.tracing) return

            if (nodeFinishedData.iteration_id) return

            const currentIndex = responseItem.workflowProcess.tracing.findIndex((item) => {
              if (!item.execution_metadata?.parallel_id) return item.id === nodeFinishedData.id

              return (
                item.id === nodeFinishedData.id &&
                item.execution_metadata?.parallel_id ===
                  nodeFinishedData.execution_metadata?.parallel_id
              )
            })
            if (currentIndex > -1) {
              responseItem.workflowProcess.tracing[currentIndex] = {
                ...responseItem.workflowProcess.tracing[currentIndex],
                ...nodeFinishedData,
              }
            }
          })
        },
        onLoopStart: ({ data: loopStartedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess) return
            if (!responseItem.workflowProcess.tracing) responseItem.workflowProcess.tracing = []
            responseItem.workflowProcess.tracing.push({
              ...loopStartedData,
              status: WorkflowRunningStatus.Running,
            })
          })
        },
        onLoopFinish: ({ data: loopFinishedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess?.tracing) return
            const tracing = responseItem.workflowProcess.tracing
            const loopIndex = tracing.findIndex(
              (item) =>
                item.node_id === loopFinishedData.node_id &&
                (item.execution_metadata?.parallel_id ===
                  loopFinishedData.execution_metadata?.parallel_id ||
                  item.parallel_id === loopFinishedData.execution_metadata?.parallel_id),
            )
            if (loopIndex > -1) {
              tracing[loopIndex] = {
                ...tracing[loopIndex],
                ...loopFinishedData,
                status: WorkflowRunningStatus.Succeeded,
              }
            }
          })
        },
        onHumanInputRequired: ({ data: humanInputRequiredData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            updatePendingHumanInputForm(responseItem, humanInputRequiredData)
            if (responseItem.workflowProcess?.tracing) {
              const currentTracingIndex = responseItem.workflowProcess.tracing.findIndex(
                (item) => item.node_id === humanInputRequiredData.node_id,
              )
              if (currentTracingIndex > -1)
                responseItem.workflowProcess.tracing[currentTracingIndex]!.status =
                  NodeRunningStatus.Paused
            }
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
        onAgentLog: ({ data }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            upsertWorkflowToolActivity(responseItem, data)
          })
        },
      }

      if (workflowEventsAbortControllerRef.current) workflowEventsAbortControllerRef.current.abort()

      streamEvents(workflowRunEventsRequest(workflowRunId), otherOptions)
    },
    [
      updateChatTreeNode,
      handleResponding,
      workflowStore,
      fetchInspectVars,
      invalidAllLastRun,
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
