import type { RefObject } from 'react'
import type { ChatConfig, ChatItem, OnFeedback } from '../types'
import type { useEmbeddedChatbot } from './hooks'
import type { Theme } from './theme/theme'
import type { AppConversationData, AppData, AppMeta, ConversationItem } from '@/models/share'
import { noop } from 'es-toolkit/function'
import { createContext, use, useMemo } from 'react'
import { AppSourceType } from '@/service/share'
import { createTheme } from './theme/theme'

export type EmbeddedChatbotContextValue = {
  appMeta: AppMeta | null
  appData: AppData | null
  appParams: ChatConfig | null
  appChatListDataLoading?: boolean
  currentConversationId: string
  currentConversationItem?: ConversationItem
  appPrevChatList: ChatItem[]
  pinnedConversationList: AppConversationData['data']
  conversationList: AppConversationData['data']
  newConversationInputs: Record<string, any>
  newConversationInputsRef: RefObject<Record<string, any>>
  handleNewConversationInputsChange: (v: Record<string, any>) => void
  inputsForms: any[]
  handleNewConversation: () => void
  handleStartChat: (callback?: () => void) => void
  handleChangeConversation: (conversationId: string) => void
  handleNewConversationCompleted: (newConversationId: string) => void
  chatShouldReloadKey: string
  conversationSession?: number
  isBelowSm: boolean
  isInstalledApp: boolean
  appSourceType: AppSourceType
  allowResetChat: boolean
  appId?: string
  disableFeedback?: boolean
  handleFeedback: OnFeedback
  currentChatInstanceRef: RefObject<{ handleStop: () => void }>
  theme?: Theme
  clearChatList?: boolean
  setClearChatList: (state: boolean) => void
  isResponding?: boolean
  setIsResponding: (state: boolean) => void
  currentConversationInputs: Record<string, any> | null
  setCurrentConversationInputs: (v: Record<string, any>) => void
  allInputsHidden: boolean
  initUserVariables?: {
    name?: string
    avatar_url?: string
  }
}

export const EmbeddedChatbotContext = createContext<EmbeddedChatbotContextValue>({
  appData: null,
  appMeta: null,
  appParams: null,
  appChatListDataLoading: false,
  currentConversationId: '',
  appPrevChatList: [],
  pinnedConversationList: [],
  conversationList: [],
  newConversationInputs: {},
  newConversationInputsRef: { current: {} },
  handleNewConversationInputsChange: noop,
  inputsForms: [],
  handleNewConversation: noop,
  handleStartChat: noop,
  handleChangeConversation: noop,
  handleNewConversationCompleted: noop,
  chatShouldReloadKey: '',
  isBelowSm: false,
  appSourceType: AppSourceType.webApp,
  isInstalledApp: false,
  allowResetChat: true,
  handleFeedback: () => Promise.resolve(),
  currentChatInstanceRef: { current: { handleStop: noop } },
  clearChatList: false,
  setClearChatList: noop,
  isResponding: false,
  setIsResponding: noop,
  currentConversationInputs: {},
  setCurrentConversationInputs: noop,
  allInputsHidden: false,
  initUserVariables: {},
})
export const useEmbeddedChatbotContext = () => use(EmbeddedChatbotContext)

type EmbeddedChatbotContextOptions = {
  isBelowSm: boolean
  conversationSession?: number
  disableFeedback?: boolean
}

export const useEmbeddedChatbotContextValue = (
  state: ReturnType<typeof useEmbeddedChatbot>,
  { isBelowSm, conversationSession, disableFeedback }: EmbeddedChatbotContextOptions,
): EmbeddedChatbotContextValue => {
  const {
    appSourceType,
    appData,
    appParams,
    appMeta,
    appChatListDataLoading,
    currentConversationId,
    currentConversationItem,
    appPrevChatList,
    pinnedConversationList,
    conversationList,
    newConversationInputs,
    newConversationInputsRef,
    handleNewConversationInputsChange,
    inputsForms,
    handleNewConversation,
    handleStartChat,
    handleChangeConversation,
    handleNewConversationCompleted,
    chatShouldReloadKey,
    isInstalledApp,
    allowResetChat,
    appId,
    handleFeedback,
    currentChatInstanceRef,
    clearChatList,
    setClearChatList,
    isResponding,
    setIsResponding,
    currentConversationInputs,
    setCurrentConversationInputs,
    allInputsHidden,
    initUserVariables,
  } = state

  const theme = useMemo(
    () =>
      createTheme(
        appData?.site?.chat_color_theme ?? null,
        appData?.site?.chat_color_theme_inverted ?? false,
      ),
    [appData?.site?.chat_color_theme, appData?.site?.chat_color_theme_inverted],
  )

  return useMemo<EmbeddedChatbotContextValue>(
    () => ({
      appSourceType,
      appData: (appData as AppData) || null,
      appParams,
      appMeta,
      appChatListDataLoading,
      currentConversationId,
      currentConversationItem,
      appPrevChatList,
      pinnedConversationList,
      conversationList,
      newConversationInputs,
      newConversationInputsRef,
      handleNewConversationInputsChange,
      inputsForms,
      handleNewConversation,
      handleStartChat,
      handleChangeConversation,
      handleNewConversationCompleted,
      chatShouldReloadKey,
      conversationSession,
      isBelowSm,
      isInstalledApp,
      allowResetChat,
      appId,
      disableFeedback,
      handleFeedback,
      currentChatInstanceRef,
      theme,
      clearChatList,
      setClearChatList,
      isResponding,
      setIsResponding,
      currentConversationInputs,
      setCurrentConversationInputs,
      allInputsHidden,
      initUserVariables,
    }),
    [
      appSourceType,
      appData,
      appParams,
      appMeta,
      appChatListDataLoading,
      currentConversationId,
      currentConversationItem,
      appPrevChatList,
      pinnedConversationList,
      conversationList,
      newConversationInputs,
      newConversationInputsRef,
      handleNewConversationInputsChange,
      inputsForms,
      handleNewConversation,
      handleStartChat,
      handleChangeConversation,
      handleNewConversationCompleted,
      chatShouldReloadKey,
      conversationSession,
      isBelowSm,
      isInstalledApp,
      allowResetChat,
      appId,
      disableFeedback,
      handleFeedback,
      currentChatInstanceRef,
      theme,
      clearChatList,
      setClearChatList,
      isResponding,
      setIsResponding,
      currentConversationInputs,
      setCurrentConversationInputs,
      allInputsHidden,
      initUserVariables,
    ],
  )
}
