import type { ReactNode } from 'react'
import type { ChatConfigContextValue, ChatContextValue } from './context'
import { useStableCallback } from '@/hooks/use-stable-callback'
import { ChatContext, ChatRespondingContext } from './context'

type ChatContextProviderProps = {
  children: ReactNode
} & ChatContextValue

export const ChatContextProvider = ({
  children,
  readonly = false,
  config,
  isResponding,
  onOpenLog,
  canOpenLog,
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

  const configContextValue: ChatConfigContextValue = {
    config,
    readonly,
    onOpenLog: stableOnOpenLog,
    canOpenLog,
    onSend: stableOnSend,
    onRegenerate: stableOnRegenerate,
    showRegenerate,
    onAnnotationEdited: stableOnAnnotationEdited,
    onAnnotationAdded: stableOnAnnotationAdded,
    onAnnotationRemoved: stableOnAnnotationRemoved,
    disableFeedback,
    onFeedback: stableOnFeedback,
    getHumanInputNodeData,
  }

  return (
    <ChatContext value={configContextValue}>
      <ChatRespondingContext value={isResponding}>{children}</ChatRespondingContext>
    </ChatContext>
  )
}
