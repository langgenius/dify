import type { ChatItem } from '../types'
import type { ChatProps } from './index'
import { createContext, use, useMemo } from 'react'

export type ChatConfigContextValue = Pick<
  ChatProps,
  | 'config'
  | 'onOpenLog'
  | 'canOpenLog'
  | 'questionIcon'
  | 'answerIcon'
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

type ChatStateContextValue = {
  chatList: ChatItem[]
  isResponding?: boolean
}

export type ChatContextValue = ChatConfigContextValue & Partial<ChatStateContextValue>

export const EMPTY_CHAT_LIST: ChatItem[] = []

const UNSET = Symbol('unset')

export const ChatContext = createContext<ChatContextValue>({
  readonly: false,
})

export const ChatRespondingContext = createContext<boolean | undefined | typeof UNSET>(UNSET)

export const ChatListContext = createContext<ChatItem[] | typeof UNSET>(UNSET)

export const useChatContextSelector = <T>(selector: (value: ChatConfigContextValue) => T): T =>
  selector(use(ChatContext))

export const useChatConfigContext = (): ChatConfigContextValue => use(ChatContext)

export const useChatIsResponding = (): boolean | undefined => {
  const responding = use(ChatRespondingContext)
  const legacyResponding = use(ChatContext).isResponding

  return responding === UNSET ? legacyResponding : responding
}

export const useChatContext = (): ChatConfigContextValue & ChatStateContextValue => {
  const configContext = use(ChatContext)
  const chatList = use(ChatListContext)
  const isResponding = use(ChatRespondingContext)

  return useMemo(
    () => ({
      ...configContext,
      chatList: chatList === UNSET ? (configContext.chatList ?? EMPTY_CHAT_LIST) : chatList,
      isResponding: isResponding === UNSET ? configContext.isResponding : isResponding,
    }),
    [configContext, chatList, isResponding],
  )
}
