import type { AppData } from '@/models/share'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { DifyLogo } from '@/app/components/base/logo/dify-logo'
import LogoHeader from '@/app/components/base/logo/logo-embedded-chat-header'
import { WebAppConnectionsProvider } from '@/app/components/share/connections/connection-provider'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { AppSourceType } from '@/service/share'
import { resolveWebAppAddress } from '@/service/webapp-address'
import ChatWrapper from './chat-wrapper'
import { EmbeddedChatbotContext, useEmbeddedChatbotContext } from './context'
import Header from './header'
import { useEmbeddedChatbot } from './hooks'
import { createTheme } from './theme/theme'
import { isDify } from './utils'

const Chatbot = () => {
  const {
    isBelowSm,
    allowResetChat,
    appData,
    appChatListDataLoading,
    chatShouldReloadKey,
    conversationSession,
    handleNewConversation,
    theme,
  } = useEmbeddedChatbotContext()
  const { t } = useTranslation(['share'])
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())

  const site = appData?.site
  const showMobileBrandBar = isBelowSm && !appData?.custom_config?.remove_webapp_brand

  const difyIcon = <LogoHeader />

  useDocumentTitle(site?.title || 'Chat')

  return (
    <div className="relative">
      <div className="flex h-screen flex-col overflow-hidden bg-chatbot-bg">
        <Header
          isBelowSm={isBelowSm}
          allowResetChat={allowResetChat}
          title={site?.title || ''}
          customerIcon={isDify() ? difyIcon : ''}
          theme={theme}
          onCreateNewChat={handleNewConversation}
        />
        <div className="flex min-h-0 grow flex-col overflow-hidden">
          <div className="flex min-h-0 grow flex-col overflow-y-auto">
            {appChatListDataLoading && <LoadingPlaceholder className="h-full" />}
            {!appChatListDataLoading && (
              <ChatWrapper key={JSON.stringify([chatShouldReloadKey, conversationSession])} />
            )}
          </div>
          {/* powered by */}
          {showMobileBrandBar && (
            <div className="flex h-8 shrink-0 items-center justify-center bg-components-chat-input-bg-mask-2 pb-1.5">
              <div className="flex shrink-0 items-center gap-1.5 px-2">
                <div className="system-2xs-medium-uppercase text-text-tertiary">
                  {t(($) => $['chat.poweredBy'], { ns: 'share' })}
                </div>
                {systemFeatures.branding.enabled && systemFeatures.branding.workspace_logo ? (
                  <img
                    src={systemFeatures.branding.workspace_logo}
                    alt="logo"
                    className="block h-4 w-auto"
                  />
                ) : appData?.custom_config?.replace_webapp_logo ? (
                  <img
                    src={`${appData?.custom_config?.replace_webapp_logo}`}
                    alt="logo"
                    className="block h-4 w-auto"
                  />
                ) : (
                  <DifyLogo alt="Dify" size="small" />
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

const EmbeddedChatbotWrapper = () => {
  const isBelowSm = useMediaQuery('(width < 40rem)', {})

  const {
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
  } = useEmbeddedChatbot(AppSourceType.webApp)
  const theme = useMemo(
    () =>
      createTheme(
        appData?.site?.chat_color_theme ?? null,
        appData?.site?.chat_color_theme_inverted ?? false,
      ),
    [appData?.site?.chat_color_theme, appData?.site?.chat_color_theme_inverted],
  )

  const address = resolveWebAppAddress()
  const chat = <Chatbot />
  const supportsConnections = appData?.mode === 'advanced-chat' && address?.kind === 'default'

  const contextValue = useMemo(
    () => ({
      appSourceType: AppSourceType.webApp,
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
      conversationSession: supportsConnections ? conversationSession : undefined,
      isBelowSm,
      isInstalledApp,
      allowResetChat,
      appId,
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
      supportsConnections,
      conversationSession,
      isBelowSm,
      isInstalledApp,
      allowResetChat,
      appId,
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

  return (
    <EmbeddedChatbotContext value={contextValue}>
      {supportsConnections ? (
        <WebAppConnectionsProvider
          address={address}
          conversationId={currentConversationId || undefined}
          selectionSession={conversationSession}
        >
          {chat}
        </WebAppConnectionsProvider>
      ) : (
        chat
      )}
    </EmbeddedChatbotContext>
  )
}

const EmbeddedChatbot = () => {
  return <EmbeddedChatbotWrapper />
}

export default EmbeddedChatbot
