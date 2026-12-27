import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import type { ReactNode, Ref } from 'react'
import type { AgentChatMessageSender, AgentPreviewChatController } from './chat-conversation'
import type { AnswerActionPosition } from '@/app/components/base/chat/chat/answer/operation'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { getFormattedAgentDebugChatTree } from './chat-history'
import { AgentPreviewChatSession } from './chat-session'

export type AgentChatRuntimeEmptyStateProps = {
  showUnconfiguredNotice: boolean
}

export type AgentChatRuntimeProps = {
  agentId: string
  answerActionPosition?: AnswerActionPosition
  agentName?: string
  agentSoulConfig?: AgentSoulConfig
  canReadCallAgentReferences?: boolean
  clearChatList: boolean
  controllerRef?: Ref<AgentPreviewChatController>
  conversationId?: string | null
  disabled?: boolean
  draftType?: 'debug_build'
  skipHistoryFetch?: boolean
  speechToTextDraftType?: 'draft' | 'debug_build'
  inputPlaceholder: string
  inputAutoFocus?: boolean
  sendButtonLabel?: string
  renderEmptyState: (props: AgentChatRuntimeEmptyStateProps) => ReactNode
  sendMessage: AgentChatMessageSender
  onClearChatListChange: (clearChatList: boolean) => void
  onConversationComplete?: (conversationId: string, workflowRunId?: string) => void
  onConversationIdChange?: (conversationId: string) => void
  onBeforeSpeechToText?: () => Promise<unknown>
  onSaveDraftBeforeRun?: () => Promise<AgentSoulConfig | void>
  onSendInterrupted?: () => void
}

const CURRENT_SESSION_KEY = 'current-session'

type CurrentChatSession = {
  conversationId: string
  conversationSessionKey: string
  inputSessionKey: string
}

export function AgentChatRuntime({
  agentId,
  answerActionPosition,
  agentName,
  agentSoulConfig,
  canReadCallAgentReferences,
  clearChatList,
  controllerRef,
  conversationId,
  disabled,
  draftType,
  skipHistoryFetch = false,
  speechToTextDraftType,
  inputPlaceholder,
  inputAutoFocus,
  sendButtonLabel,
  renderEmptyState,
  sendMessage,
  onClearChatListChange,
  onConversationComplete,
  onConversationIdChange,
  onBeforeSpeechToText,
  onSendInterrupted,
  onSaveDraftBeforeRun,
}: AgentChatRuntimeProps) {
  const [currentSession, setCurrentSession] = useState<CurrentChatSession | null>(null)
  const [latchedEmptyConversationId, setLatchedEmptyConversationId] = useState<string | null>(() =>
    conversationId && skipHistoryFetch ? conversationId : null,
  )
  if (conversationId && skipHistoryFetch && latchedEmptyConversationId !== conversationId) {
    setLatchedEmptyConversationId(conversationId)
  } else if (latchedEmptyConversationId && latchedEmptyConversationId !== conversationId) {
    setLatchedEmptyConversationId(null)
  }
  const handleClearChatListChange = (nextClearChatList: boolean) => {
    if (!nextClearChatList) setCurrentSession(null)
    onClearChatListChange(nextClearChatList)
  }
  const shouldFetchHistory =
    !!conversationId && !skipHistoryFetch && latchedEmptyConversationId !== conversationId
  const historyQuery = useQuery(
    consoleQuery.agent.byAgentId.chatMessages.get.queryOptions({
      input: shouldFetchHistory
        ? {
            params: {
              agent_id: agentId,
            },
            query: {
              conversation_id: conversationId,
            },
          }
        : skipToken,
    }),
  )
  const sessionOfConversation =
    conversationId && conversationId === currentSession?.conversationId ? currentSession : null
  // A loaded conversation remounts when its history is updated elsewhere; one this session sends
  // in keeps its keys, so the session's own history refresh cannot unmount an in-flight answer.
  const inputSessionKey = !conversationId
    ? CURRENT_SESSION_KEY
    : (sessionOfConversation?.inputSessionKey ?? conversationId)
  const conversationSessionKey = !conversationId
    ? CURRENT_SESSION_KEY
    : (sessionOfConversation?.conversationSessionKey ??
      `${conversationId}-${historyQuery.dataUpdatedAt}`)
  const handleCurrentSessionConversationIdChange = (sessionConversationId: string) => {
    setCurrentSession((current) => {
      if (current?.conversationId === sessionConversationId) return current
      return sessionConversationId === conversationId
        ? { conversationId: sessionConversationId, inputSessionKey, conversationSessionKey }
        : {
            conversationId: sessionConversationId,
            inputSessionKey: CURRENT_SESSION_KEY,
            conversationSessionKey: CURRENT_SESSION_KEY,
          }
    })
  }
  const initialChatTree = getFormattedAgentDebugChatTree(historyQuery.data?.data ?? [])
  if (shouldFetchHistory && historyQuery.isPending && !sessionOfConversation) {
    return <LoadingPlaceholder />
  }

  return (
    <AgentPreviewChatSession
      key={inputSessionKey}
      conversationSessionKey={conversationSessionKey}
      agentId={agentId}
      answerActionPosition={answerActionPosition}
      agentName={agentName}
      agentSoulConfig={agentSoulConfig}
      canReadCallAgentReferences={canReadCallAgentReferences}
      clearChatList={clearChatList}
      controllerRef={controllerRef}
      conversationId={conversationId}
      disabled={disabled}
      draftType={draftType}
      speechToTextDraftType={speechToTextDraftType}
      initialChatTree={initialChatTree}
      inputPlaceholder={inputPlaceholder}
      inputAutoFocus={inputAutoFocus}
      sendButtonLabel={sendButtonLabel}
      renderEmptyState={renderEmptyState}
      sendMessage={sendMessage}
      onClearChatListChange={handleClearChatListChange}
      onConversationComplete={onConversationComplete}
      onConversationIdChange={onConversationIdChange}
      onCurrentSessionConversationIdChange={handleCurrentSessionConversationIdChange}
      onBeforeSpeechToText={onBeforeSpeechToText}
      onSendInterrupted={onSendInterrupted}
      onSaveDraftBeforeRun={onSaveDraftBeforeRun}
    />
  )
}
