import type { ChatProps } from './index'
import { createContext, use } from 'react'

export type ChatConfigContextValue = Pick<
  ChatProps,
  | 'config'
  | 'onOpenLog'
  | 'canOpenLog'
  | 'onSend'
  | 'onRegenerate'
  | 'showRegenerate'
  | 'onAnnotationEdited'
  | 'onAnnotationAdded'
  | 'onAnnotationRemoved'
  | 'disableFeedback'
  | 'onFeedback'
  | 'getHumanInputNodeData'
> & {
  readonly?: boolean
}

export type ChatContextValue = ChatConfigContextValue & {
  isResponding?: boolean
}

const UNSET = Symbol('unset')

export const ChatContext = createContext<ChatContextValue>({
  readonly: false,
})

export const ChatRespondingContext = createContext<boolean | undefined | typeof UNSET>(UNSET)

export const useChatConfigContext = (): ChatConfigContextValue => use(ChatContext)

export const useChatIsResponding = (): boolean | undefined => {
  const responding = use(ChatRespondingContext)
  return responding === UNSET ? use(ChatContext).isResponding : responding
}
