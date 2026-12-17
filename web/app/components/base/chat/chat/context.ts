'use client'

import type { ChatItem } from '../types'
import type { ChatProps } from './index'
import { createContext as createReactContext, use, useMemo } from 'react'
import { createContext, useContextSelector } from 'use-context-selector'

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
  | 'annotationControls'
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

export const ChatRespondingContext = createReactContext<boolean | undefined | typeof UNSET>(UNSET)

export const ChatListContext = createReactContext<ChatItem[] | typeof UNSET>(UNSET)

export const useChatContextSelector = <T>(selector: (value: ChatConfigContextValue) => T): T =>
  useContextSelector(ChatContext, selector)

export const useChatConfigContext = (): ChatConfigContextValue =>
  useContextSelector(ChatContext, (value) => value)

export const useChatIsResponding = (): boolean | undefined => {
  const responding = use(ChatRespondingContext)
  const legacyResponding = useContextSelector(ChatContext, (value) => value.isResponding)

  return responding === UNSET ? legacyResponding : responding
}

export const useChatContext = (): ChatConfigContextValue & ChatStateContextValue => {
  const configContext = useContextSelector(ChatContext, (value) => value)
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
