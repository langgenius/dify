import type { InstalledAppResponse } from '@dify/contracts/api/console/installed-apps/types.gen'
import type { ChatProps } from '../chat'
import { cn } from '@langgenius/dify-ui/cn'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { InstalledAppConnectionsProvider } from '@/app/components/explore/installed-app/connections/provider'
import { WebAppConnectionsProvider } from '@/app/components/share/connections/connection-provider'
import useDocumentTitle from '@/hooks/use-document-title'
import { resolveWebAppAddress } from '@/service/webapp-address'
import { createTheme } from '../embedded-chatbot/theme/theme'
import ChatWrapper from './chat-wrapper'
import { ChatWithHistoryContext, useChatWithHistoryContext } from './context'
import Header from './header'
import HeaderInMobile from './header-in-mobile'
import { useChatWithHistory } from './hooks'
import Sidebar from './sidebar'

const CollapsedSidePanel = () => {
  const [showSidePanel, setShowSidePanel] = useState(false)
  const sidePanelHasFocusRef = useRef(false)
  const sidePanelHoveredRef = useRef(false)
  const sidePanelBlurTimeout = useTimeout()

  return (
    <div
      className={cn(
        'absolute top-0 z-20 flex h-full w-[256px] flex-col p-2 transition-all duration-500 ease-in-out',
        showSidePanel ? 'inset-s-0' : '-inset-s-62',
      )}
      onMouseEnter={() => {
        sidePanelHoveredRef.current = true
        setShowSidePanel(true)
      }}
      onFocusCapture={() => {
        // React focus events include the sidebar's portalled menus and dialogs.
        sidePanelBlurTimeout.clear()
        sidePanelHasFocusRef.current = true
      }}
      onBlurCapture={() => {
        sidePanelHasFocusRef.current = false
        // Native Tab can flush microtasks between blur and focus. Wait until
        // the focus transition finishes, including moves through portals.
        sidePanelBlurTimeout.start(0, () => {
          if (!sidePanelHasFocusRef.current && !sidePanelHoveredRef.current) setShowSidePanel(false)
        })
      }}
      onMouseLeave={() => {
        sidePanelHoveredRef.current = false
        if (!sidePanelHasFocusRef.current) setShowSidePanel(false)
      }}
    >
      <div inert={!showSidePanel} className="flex min-h-0 grow">
        <Sidebar isPanel panelVisible={showSidePanel} />
      </div>
    </div>
  )
}

type ChatWithHistoryProps = {
  className?: string
}
const ChatWithHistory = ({ className }: ChatWithHistoryProps) => {
  const {
    appData,
    appChatListDataLoading,
    chatShouldReloadKey,
    conversationSession,
    isBelowSm,
    sidebarCollapseState,
  } = useChatWithHistoryContext()
  const isSidebarCollapsed = sidebarCollapseState
  const site = appData?.site

  const sidebarToggleRef = useRef<HTMLButtonElement>(null)
  const previousSidebarCollapsedRef = useRef(isSidebarCollapsed)

  useLayoutEffect(() => {
    if (previousSidebarCollapsedRef.current !== isSidebarCollapsed) {
      sidebarToggleRef.current?.focus()
      previousSidebarCollapsedRef.current = isSidebarCollapsed
    }
  }, [isSidebarCollapsed])

  useDocumentTitle(site?.title || 'Chat')

  return (
    <div
      className={cn('flex h-full bg-background-default-burn', isBelowSm && 'flex-col', className)}
    >
      {!isBelowSm && (
        <div
          inert={isSidebarCollapsed}
          className={cn(
            'flex w-59 flex-col p-1 pe-0 transition-all duration-200 ease-in-out',
            isSidebarCollapsed && 'w-0 overflow-hidden p-0!',
          )}
        >
          <Sidebar toggleButtonRef={!isSidebarCollapsed ? sidebarToggleRef : undefined} />
        </div>
      )}
      {isBelowSm && <HeaderInMobile />}
      <div className={cn('relative grow p-2', isBelowSm && 'h-[calc(100%-56px)] p-0')}>
        {!isBelowSm && isSidebarCollapsed && <CollapsedSidePanel />}
        <div
          className={cn(
            'flex h-full flex-col overflow-hidden border-[0,5px] border-components-panel-border-subtle bg-chatbot-bg',
            isBelowSm ? 'rounded-t-2xl' : 'rounded-2xl',
          )}
        >
          {!isBelowSm && (
            <Header toggleButtonRef={isSidebarCollapsed ? sidebarToggleRef : undefined} />
          )}
          {appChatListDataLoading && <LoadingPlaceholder className="h-full" />}
          {!appChatListDataLoading && (
            <ChatWrapper key={JSON.stringify([chatShouldReloadKey, conversationSession])} />
          )}
        </div>
      </div>
    </div>
  )
}

type ChatWithHistoryWrapProps = {
  installedAppInfo?: InstalledAppResponse
  className?: string
  isNewAgent?: boolean
  renderAgentContent?: ChatProps['renderAgentContent']
}
const ChatWithHistoryWrap = ({
  installedAppInfo,
  className,
  isNewAgent = false,
  renderAgentContent,
}: ChatWithHistoryWrapProps) => {
  const isBelowSm = useMediaQuery('(width < 40rem)', {})

  const {
    appData,
    appParams,
    appMeta,
    appChatListDataLoading,
    currentConversationId,
    currentConversationItem,
    appPrevChatTree,
    pinnedConversationList,
    conversationList,
    newConversationInputs,
    newConversationInputsRef,
    handleNewConversationInputsChange,
    inputsForms,
    handleNewConversation,
    handleStartChat,
    handleChangeConversation,
    handlePinConversation,
    handleUnpinConversation,
    handleDeleteConversation,
    conversationRenaming,
    handleRenameConversation,
    handleNewConversationCompleted,
    chatShouldReloadKey,
    conversationSession,
    isInstalledApp,
    appId,
    handleFeedback,
    currentChatInstanceRef,
    sidebarCollapseState,
    handleSidebarCollapse,
    clearChatList,
    setClearChatList,
    isResponding,
    setIsResponding,
    currentConversationInputs,
    setCurrentConversationInputs,
    allInputsHidden,
    initUserVariables,
  } = useChatWithHistory(installedAppInfo, { isNewAgent })
  const theme = useMemo(
    () =>
      createTheme(
        appData?.site?.chat_color_theme ?? null,
        appData?.site?.chat_color_theme_inverted ?? false,
      ),
    [appData?.site?.chat_color_theme, appData?.site?.chat_color_theme_inverted],
  )

  const address = resolveWebAppAddress()
  const chat = <ChatWithHistory className={className} />
  const supportsInstalledConnections = installedAppInfo?.app.mode === 'advanced-chat'
  const supportsWebAppConnections =
    !isInstalledApp &&
    !isNewAgent &&
    appData?.mode === 'advanced-chat' &&
    address?.kind === 'default'

  const contextValue = useMemo(
    () => ({
      appData,
      appParams,
      appMeta,
      appChatListDataLoading,
      currentConversationId,
      currentConversationItem,
      appPrevChatTree,
      pinnedConversationList,
      conversationList,
      newConversationInputs,
      newConversationInputsRef,
      handleNewConversationInputsChange,
      inputsForms,
      handleNewConversation,
      handleStartChat,
      handleChangeConversation,
      handlePinConversation,
      handleUnpinConversation,
      handleDeleteConversation,
      conversationRenaming,
      handleRenameConversation,
      handleNewConversationCompleted,
      chatShouldReloadKey,
      conversationSession:
        supportsInstalledConnections || supportsWebAppConnections ? conversationSession : undefined,
      isBelowSm,
      isInstalledApp,
      appId,
      handleFeedback,
      currentChatInstanceRef,
      theme,
      sidebarCollapseState,
      handleSidebarCollapse,
      clearChatList,
      setClearChatList,
      isResponding,
      setIsResponding,
      currentConversationInputs,
      setCurrentConversationInputs,
      allInputsHidden,
      initUserVariables,
      isNewAgent,
      renderAgentContent,
    }),
    [
      appData,
      appParams,
      appMeta,
      appChatListDataLoading,
      currentConversationId,
      currentConversationItem,
      appPrevChatTree,
      pinnedConversationList,
      conversationList,
      newConversationInputs,
      newConversationInputsRef,
      handleNewConversationInputsChange,
      inputsForms,
      handleNewConversation,
      handleStartChat,
      handleChangeConversation,
      handlePinConversation,
      handleUnpinConversation,
      handleDeleteConversation,
      conversationRenaming,
      handleRenameConversation,
      handleNewConversationCompleted,
      chatShouldReloadKey,
      supportsInstalledConnections,
      supportsWebAppConnections,
      conversationSession,
      isBelowSm,
      isInstalledApp,
      appId,
      handleFeedback,
      currentChatInstanceRef,
      theme,
      sidebarCollapseState,
      handleSidebarCollapse,
      clearChatList,
      setClearChatList,
      isResponding,
      setIsResponding,
      currentConversationInputs,
      setCurrentConversationInputs,
      allInputsHidden,
      initUserVariables,
      isNewAgent,
      renderAgentContent,
    ],
  )

  return (
    <ChatWithHistoryContext value={contextValue}>
      {supportsInstalledConnections ? (
        <InstalledAppConnectionsProvider
          key={installedAppInfo.id}
          installedAppId={installedAppInfo.id}
          conversationId={currentConversationId || undefined}
          selectionSession={conversationSession}
        >
          {chat}
        </InstalledAppConnectionsProvider>
      ) : supportsWebAppConnections ? (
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
    </ChatWithHistoryContext>
  )
}

const ChatWithHistoryWrapWithCheckToken = ({
  installedAppInfo,
  className,
  isNewAgent,
  renderAgentContent,
}: ChatWithHistoryWrapProps) => {
  return (
    <ChatWithHistoryWrap
      installedAppInfo={installedAppInfo}
      className={className}
      isNewAgent={isNewAgent}
      renderAgentContent={renderAgentContent}
    />
  )
}

export default ChatWithHistoryWrapWithCheckToken
