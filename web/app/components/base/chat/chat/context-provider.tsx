'use client'

import type { ReactNode } from 'react'
import type { ChatConfigContextValue, ChatContextValue } from './context'
import { useMemo } from 'react'
import { ChatContext, ChatListContext, ChatRespondingContext, EMPTY_CHAT_LIST } from './context'
import { useStableCallback } from './use-stable-callback'

type ChatContextProviderProps = {
  children: ReactNode
} & ChatContextValue

export const ChatContextProvider = ({
  children,
  readonly = false,
  config,
  isResponding,
  chatList,
  onOpenLog,
  canOpenLog,
  questionIcon,
  answerIcon,
  onSend,
  onRegenerate,
  showRegenerate,
  onAnnotationEdited,
  onAnnotationAdded,
  onAnnotationRemoved,
  disableFeedback,
  onFeedback,
  getHumanInputNodeData,
}: ChatContextProviderProps) => {
  const stableOnOpenLog = useStableCallback(onOpenLog)
  const stableOnSend = useStableCallback(onSend)
  const stableOnRegenerate = useStableCallback(onRegenerate)
  const stableOnAnnotationEdited = useStableCallback(onAnnotationEdited)
  const stableOnAnnotationAdded = useStableCallback(onAnnotationAdded)
  const stableOnAnnotationRemoved = useStableCallback(onAnnotationRemoved)
  const stableOnFeedback = useStableCallback(onFeedback)

  const configContextValue = useMemo<ChatConfigContextValue>(
    () => ({
      config,
      readonly,
      onOpenLog: stableOnOpenLog,
      canOpenLog,
      questionIcon,
      answerIcon,
      onSend: stableOnSend,
      onRegenerate: stableOnRegenerate,
      showRegenerate,
      onAnnotationEdited: stableOnAnnotationEdited,
      onAnnotationAdded: stableOnAnnotationAdded,
      onAnnotationRemoved: stableOnAnnotationRemoved,
      disableFeedback,
      onFeedback: stableOnFeedback,
      getHumanInputNodeData,
    }),
    [
      config,
      readonly,
      stableOnOpenLog,
      canOpenLog,
      questionIcon,
      answerIcon,
      stableOnSend,
      stableOnRegenerate,
      showRegenerate,
      stableOnAnnotationEdited,
      stableOnAnnotationAdded,
      stableOnAnnotationRemoved,
      disableFeedback,
      stableOnFeedback,
      getHumanInputNodeData,
    ],
  )

  const normalizedChatList = chatList ?? EMPTY_CHAT_LIST

  return (
    // oxlint-disable-next-line eslint-react/no-context-provider -- use-context-selector requires its Provider component.
    <ChatContext.Provider value={configContextValue}>
      <ChatRespondingContext value={isResponding}>
        <ChatListContext value={normalizedChatList}>{children}</ChatListContext>
      </ChatRespondingContext>
    </ChatContext.Provider>
  )
}
