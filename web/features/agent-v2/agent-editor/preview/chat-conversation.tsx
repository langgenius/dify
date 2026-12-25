import type {
  AgentSoulConfig,
  CallTargetIdentity,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/agent/types.gen'
import type { ComponentProps, Ref } from 'react'
import type { AgentPreviewChatConfig } from './chat-config'
import type { AnswerActionPosition } from '@/app/components/base/chat/chat/answer/operation'
import type { InputForm } from '@/app/components/base/chat/chat/type'
import type { ChatItem, ChatItemInTree, OnSend } from '@/app/components/base/chat/types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { SpeechToTextTarget } from '@/app/components/base/voice-input/types'
import type { AgentComposerModel } from '@/features/agent-v2/agent-composer/form-state'
import type { Inputs } from '@/models/debug'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { skipToken, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { useTranslation } from 'react-i18next'
import { AgentCallActivity } from '@/app/components/base/chat/chat/answer/agent-call-activity'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import { useChat } from '@/app/components/base/chat/chat/hooks'
import { getLastAnswer, isValidGeneratedAnswer } from '@/app/components/base/chat/utils'
import { TextLink } from '@/app/components/base/text-link'
import { toast } from '@/app/notifications'
import { useDocLink } from '@/context/i18n'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleClient, consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { useCallAgentPresentation } from '../configuration/call-agents/use-agent-presentation'
import { getAgentSoulInputs, getAgentSoulInputsForm } from './chat-config'
import styles from './chat-layout.module.css'

const Chat = lazy(() => import('@/app/components/base/chat/chat'))

const stopAgentChatMessageResponding = (agentId: string, taskId: string) => {
  return consoleClient.agent.byAgentId.chatMessages.byTaskId.stop.post({
    params: {
      agent_id: agentId,
      task_id: taskId,
    },
  })
}

const fetchAgentSuggestedQuestions = (agentId: string, messageId: string) => {
  return consoleClient.agent.byAgentId.chatMessages.byMessageId.suggestedQuestions.get({
    params: {
      agent_id: agentId,
      message_id: messageId,
    },
  })
}

type AgentChatHandleSend = ReturnType<typeof useChat>['handleSend']

export type AgentChatMessageRequest = {
  agentId: string
  callbacks: Parameters<AgentChatHandleSend>[2]
  data: Parameters<AgentChatHandleSend>[1]
  handleSend: AgentChatHandleSend
}

export type AgentChatMessageSender = (
  request: AgentChatMessageRequest,
) => ReturnType<AgentChatHandleSend>

export type AgentPreviewChatRuntimeState = {
  isEmptyChat: boolean
  isResponding: boolean
  isSendPending: boolean
}

export type AgentPreviewChatController = {
  send: OnSend
  stop: () => void
}

function PreviewRosterCallActivity({
  agentId,
  target,
  messageSource,
  calls,
  responding,
}: {
  agentId: string
  target: CallTargetIdentity
  messageSource: ComponentProps<typeof AgentCallActivity>['messageSource']
  calls: ConsoleCallLogDetail[]
  responding?: boolean
}) {
  const latest = calls.at(-1)
  const needsReference =
    latest?.status === 'not_executed'
      ? latest.status_details.reason !== 'forbidden'
      : target.kind === 'external'
  const reference = useQuery(
    consoleQuery.agent.byAgentId.composer.callAgents.references.get.queryOptions({
      input: needsReference ? { params: { agent_id: agentId } } : skipToken,
      select: ({ items }) =>
        items.find(
          (item) =>
            item.target.id === target.id &&
            item.target.kind === target.kind &&
            item.state !== 'forbidden',
        )?.name,
      meta: { errorToast: false },
    }),
  )
  const name = needsReference && reference.isSuccess ? reference.data : undefined
  const { icon } = useCallAgentPresentation(target, target.kind === 'external' ? name : undefined)

  return (
    <AgentCallActivity
      calls={calls}
      messageSource={messageSource}
      name={name ?? undefined}
      icon={name ? icon : undefined}
      responding={responding}
    />
  )
}

export function AgentPreviewChatConversation({
  ref,
  agentId,
  answerActionPosition,
  agentSoulConfig,
  chatContentClassName,
  canReadCallAgentReferences,
  clearChatList,
  config,
  conversationId,
  currentModel: _currentModel,
  draftType,
  initialChatTree,
  inputs,
  inputsForm,
  sendButtonLabel,
  sendMessage,
  speechToTextTarget,
  onBeforeSpeechToText,
  onClearChatListChange,
  onConversationComplete,
  onConversationIdChange,
  onCurrentSessionConversationIdChange,
  onRuntimeStateChange,
  onSaveDraftBeforeRun,
  onSendInterrupted,
}: {
  ref: Ref<AgentPreviewChatController>
  agentId: string
  answerActionPosition?: AnswerActionPosition
  agentSoulConfig?: AgentSoulConfig
  chatContentClassName: string
  canReadCallAgentReferences?: boolean
  clearChatList: boolean
  config: AgentPreviewChatConfig
  conversationId?: string | null
  currentModel?: AgentComposerModel
  draftType?: 'debug_build'
  initialChatTree: ChatItemInTree[]
  inputs: Inputs
  inputsForm: InputForm[]
  sendButtonLabel?: string
  sendMessage: AgentChatMessageSender
  speechToTextTarget: SpeechToTextTarget
  onBeforeSpeechToText?: () => Promise<unknown>
  onClearChatListChange: (clearChatList: boolean) => void
  onConversationComplete?: (conversationId: string, workflowRunId?: string) => void
  onConversationIdChange?: (conversationId: string) => void
  onCurrentSessionConversationIdChange: (conversationId: string) => void
  onRuntimeStateChange: (state: AgentPreviewChatRuntimeState) => void
  onSaveDraftBeforeRun?: () => Promise<AgentSoulConfig | void>
  onSendInterrupted?: () => void
}) {
  const { t } = useTranslation(['agentV2'])
  const docLink = useDocLink()
  const queryClient = useQueryClient()
  const runLimitToastId = `agent-run-limit:${agentId}`
  const mountedRunLimitToastIdRef = useRef<string | null>(null)
  useEffect(() => {
    mountedRunLimitToastIdRef.current = runLimitToastId
    return () => {
      if (mountedRunLimitToastIdRef.current === runLimitToastId)
        mountedRunLimitToastIdRef.current = null
      toast.dismiss(runLimitToastId)
    }
  }, [runLimitToastId])
  const { data: userProfile } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile,
  })
  const sendInterruptedRef = useRef(false)
  const [isSendPending, setIsSendPending] = useState(false)
  const notifySendInterrupted = useCallback(() => {
    if (sendInterruptedRef.current) return

    sendInterruptedRef.current = true
    onSendInterrupted?.()
  }, [onSendInterrupted])
  const {
    chatList,
    setTargetMessageId,
    isResponding,
    handleSend,
    suggestedQuestions,
    handleStop,
    handleAnnotationAdded,
    handleAnnotationEdited,
    handleAnnotationRemoved,
  } = useChat(
    config,
    {
      inputs,
      inputsForm,
    },
    initialChatTree,
    (taskId) => {
      return stopAgentChatMessageResponding(agentId, taskId)
    },
    clearChatList,
    onClearChatListChange,
    conversationId ?? undefined,
    { isNewAgent: true },
  )

  const doSend: OnSend = useCallback(
    async (message, files, isRegenerate = false, parentAnswer: ChatItem | null = null) => {
      sendInterruptedRef.current = false
      setIsSendPending(true)
      let sendStarted = false

      return await runWithCleanup(
        async () => {
          try {
            const preparedAgentSoulConfig = await onSaveDraftBeforeRun?.()
            const runtimeAgentSoulConfig = preparedAgentSoulConfig || agentSoulConfig
            const runtimeInputsForm = preparedAgentSoulConfig
              ? getAgentSoulInputsForm(runtimeAgentSoulConfig)
              : inputsForm
            const runtimeInputs = preparedAgentSoulConfig
              ? getAgentSoulInputs(runtimeInputsForm)
              : inputs
            const data: Record<string, unknown> = {
              query: message,
              inputs: runtimeInputs,
              overrideInputsForm: runtimeInputsForm,
              parent_message_id:
                (isRegenerate ? parentAnswer?.id : getLastAnswer(chatList)?.id) || null,
            }
            if (draftType) data.draft_type = draftType

            if (files?.length) data.files = files

            // Continuing a loaded conversation makes it this session's, so refreshing its history
            // after the answer must not remount the conversation and drop the completion.
            if (conversationId) onCurrentSessionConversationIdChange(conversationId)
            sendMessage({
              agentId,
              data: data as Parameters<typeof handleSend>[1],
              handleSend,
              callbacks: {
                onGetConversationMessages: async (conversationId) => {
                  return queryClient.query({
                    ...consoleQuery.agent.byAgentId.chatMessages.get.queryOptions({
                      input: {
                        params: {
                          agent_id: agentId,
                        },
                        query: {
                          conversation_id: conversationId,
                        },
                      },
                    }),
                    staleTime: 0,
                  })
                },
                onGetSuggestedQuestions: (responseItemId) =>
                  fetchAgentSuggestedQuestions(agentId, responseItemId),
                onNotifyError: (message, errorCode) => {
                  if (errorCode === 'agent_run_limit_exceeded') {
                    if (mountedRunLimitToastIdRef.current !== runLimitToastId) return
                    // The backend currently uses the same code for time and request-count limits.
                    // Pydantic AI's request-count error includes its `request_limit` field name.
                    const errorMessage = message.includes('request_limit')
                      ? t(
                          ($) =>
                            $[
                              'agentDetail.configure.preview.errors.agentModelRequestLimitExceeded'
                            ],
                        )
                      : t(($) => $['agentDetail.configure.preview.errors.agentRunLimitExceeded'])
                    toast.error(errorMessage, {
                      id: runLimitToastId,
                      description: (
                        <TextLink
                          href={docLink('/use-dify/build/new-agent/build#publish')}
                          target="_blank"
                          onClick={() => toast.dismiss(runLimitToastId)}
                        >
                          {t(($) => $['agentDetail.configure.rightPanel.learnMore'])}
                        </TextLink>
                      ),
                      timeout: 0,
                    })
                  }
                },
                onConversationComplete: (completedConversationId, workflowRunId) => {
                  if (completedConversationId && completedConversationId !== conversationId)
                    onCurrentSessionConversationIdChange(completedConversationId)
                  onConversationIdChange?.(completedConversationId)
                  onConversationComplete?.(completedConversationId, workflowRunId)
                },
                onSendSettled: (hasError) => {
                  setIsSendPending(false)
                  if (hasError) notifySendInterrupted()
                },
              },
            })
            sendStarted = true
          } catch {
            return false
          }
        },
        () => {
          if (!sendStarted) setIsSendPending(false)
        },
      )
    },
    [
      agentId,
      agentSoulConfig,
      chatList,
      conversationId,
      draftType,
      docLink,
      handleSend,
      inputs,
      inputsForm,
      notifySendInterrupted,
      onConversationComplete,
      onConversationIdChange,
      onCurrentSessionConversationIdChange,
      onSaveDraftBeforeRun,
      queryClient,
      runLimitToastId,
      sendMessage,
      t,
    ],
  )

  const doStopResponding = useCallback(async () => {
    if (await handleStop()) notifySendInterrupted()
  }, [handleStop, notifySendInterrupted])

  const doRegenerate = useCallback(
    (chatItem: ChatItem, editedQuestion?: { message: string; files?: FileEntity[] }) => {
      const question = editedQuestion
        ? chatItem
        : chatList.find((item) => item.id === chatItem.parentMessageId)
      if (!question) return

      const parentAnswer = chatList.find((item) => item.id === question.parentMessageId)
      void doSend(
        editedQuestion ? editedQuestion.message : question.content,
        editedQuestion ? editedQuestion.files : question.message_files,
        true,
        isValidGeneratedAnswer(parentAnswer) ? parentAnswer : null,
      )
    },
    [chatList, doSend],
  )
  const isEmptyChat = chatList.length === 0
  const sendButtonLoading = isEmptyChat && !!sendButtonLabel && (isSendPending || isResponding)
  const renderAgentContent = useCallback(
    (props: ComponentProps<typeof AgentRosterResponseContent>) => (
      <AgentRosterResponseContent
        {...props}
        renderAgentCall={(calls, responding) => {
          const { target_id: id, target_kind: kind } = calls[0]
          const messageSource = props.item.conversationId
            ? {
                agent_id: agentId,
                conversation_id: props.item.conversationId,
                message_id: props.item.id,
              }
            : undefined
          return kind === 'temporary' || !canReadCallAgentReferences ? (
            <AgentCallActivity
              calls={calls}
              messageSource={messageSource}
              responding={responding}
            />
          ) : (
            <PreviewRosterCallActivity
              agentId={agentId}
              target={{ id, kind }}
              messageSource={messageSource}
              calls={calls}
              responding={responding}
            />
          )
        }}
      />
    ),
    [agentId, canReadCallAgentReferences],
  )
  useImperativeHandle(ref, () => ({ send: doSend, stop: doStopResponding }), [
    doSend,
    doStopResponding,
  ])
  useLayoutEffect(() => {
    onRuntimeStateChange({
      isEmptyChat,
      isResponding,
      isSendPending,
    })
  }, [isEmptyChat, isResponding, isSendPending, onRuntimeStateChange])

  return (
    <Suspense fallback={null}>
      <Chat
        answerActionPosition={answerActionPosition}
        config={config}
        speechToTextTarget={speechToTextTarget}
        onBeforeSpeechToText={onBeforeSpeechToText}
        chatList={chatList}
        isResponding={isResponding}
        sendButtonLabel={isEmptyChat ? sendButtonLabel : undefined}
        sendButtonLoading={sendButtonLoading}
        chatContainerClassName={isEmptyChat ? 'pt-2 pb-22!' : 'scrollbar-gutter-both pt-6'}
        chatContainerInnerClassName={cn(
          'mx-auto',
          chatContentClassName,
          isEmptyChat ? 'px-12' : cn('px-3', styles.transcript),
        )}
        chatFooterClassName={
          isEmptyChat ? 'hidden' : cn('inset-x-0 mx-auto px-3 pt-10', chatContentClassName)
        }
        chatFooterInnerClassName="max-w-full"
        suggestedQuestions={suggestedQuestions}
        onSend={doSend}
        inputs={inputs}
        inputsForm={inputsForm}
        onRegenerate={doRegenerate}
        switchSibling={(siblingMessageId) => setTargetMessageId(siblingMessageId)}
        onStopResponding={doStopResponding}
        noChatInput
        showRegenerate
        questionIcon={
          <Avatar size="xl" role="img" aria-label={userProfile.name}>
            <AvatarFallback>{getAvatarInitial(userProfile.name)}</AvatarFallback>
            <AvatarImage src={userProfile.avatar_url || undefined} alt="" />
          </Avatar>
        }
        onAnnotationEdited={handleAnnotationEdited}
        onAnnotationAdded={handleAnnotationAdded}
        onAnnotationRemoved={handleAnnotationRemoved}
        renderAgentContent={renderAgentContent}
        noSpacing
      />
    </Suspense>
  )
}
