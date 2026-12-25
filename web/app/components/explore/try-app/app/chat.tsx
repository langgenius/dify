import type { TrialAppDetailResponse } from '@dify/contracts/api/console/trial-apps/types.gen'
import type { EmbeddedChatbotContextValue } from '@/app/components/base/chat/embedded-chatbot/context'
import { Alert, AlertClose, AlertTitle } from '@langgenius/dify-ui/alert'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { memo, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import ChatWrapper from '@/app/components/base/chat/embedded-chatbot/chat-wrapper'
import { EmbeddedChatbotContext } from '@/app/components/base/chat/embedded-chatbot/context'
import { useEmbeddedChatbot } from '@/app/components/base/chat/embedded-chatbot/hooks'
import ViewFormDropdown from '@/app/components/base/chat/embedded-chatbot/inputs-form/view-form-dropdown'
import { createTheme } from '@/app/components/base/chat/embedded-chatbot/theme/theme'
import { AppSourceType } from '@/service/share'

type Props = {
  appId: string
  appDetail: TrialAppDetailResponse
  className: string
}

const TryApp = ({ appId, appDetail, className }: Props) => {
  const { t } = useTranslation(['explore', 'share', 'common'])
  const isBelowSm = useMediaQuery('(width < 40rem)', {})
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
    handleNewConversation: handleChatNewConversation,
    handleStartChat,
    handleChangeConversation,
    handleNewConversationCompleted,
    chatShouldReloadKey,
    conversationSession,
    isInstalledApp,
    allowResetChat,
    appId: chatAppId,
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
    removeConversationIdInfo,
  } = useEmbeddedChatbot(AppSourceType.tryApp, appId)
  const theme = useMemo(
    () =>
      createTheme(
        appData?.site?.chat_color_theme ?? null,
        appData?.site?.chat_color_theme_inverted ?? false,
      ),
    [appData?.site?.chat_color_theme, appData?.site?.chat_color_theme_inverted],
  )
  useEffect(() => {
    if (appId) removeConversationIdInfo()
  }, [appId, removeConversationIdInfo])
  const [isHideTryNotice, setIsHideTryNotice] = useState(false)

  const handleNewConversation = () => {
    removeConversationIdInfo()
    handleChatNewConversation()
  }
  const contextValue = useMemo<EmbeddedChatbotContextValue>(
    () => ({
      appSourceType,
      appData: (appData as EmbeddedChatbotContextValue['appData']) || null,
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
      handleNewConversation: handleChatNewConversation,
      handleStartChat,
      handleChangeConversation,
      handleNewConversationCompleted,
      chatShouldReloadKey,
      conversationSession,
      isBelowSm,
      isInstalledApp,
      allowResetChat,
      appId: chatAppId,
      disableFeedback: true,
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
      handleChatNewConversation,
      handleStartChat,
      handleChangeConversation,
      handleNewConversationCompleted,
      chatShouldReloadKey,
      conversationSession,
      isBelowSm,
      isInstalledApp,
      allowResetChat,
      chatAppId,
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
      <div className={cn('flex h-full flex-col rounded-2xl bg-background-section-burn', className)}>
        <div className="flex shrink-0 justify-between p-3">
          <div className="flex grow items-center space-x-2">
            <AppIcon size="large" icon={appDetail.site} />
            <div
              className="grow truncate system-md-semibold text-text-primary"
              title={appDetail.name}
            >
              {appDetail.name}
            </div>
          </div>
          <div className="flex items-center gap-1">
            {currentConversationId && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <IconButton
                      size="lg"
                      aria-label={t(($) => $['chat.resetChat'], { ns: 'share' })}
                      onClick={handleNewConversation}
                    >
                      <span aria-hidden="true" className="i-ri-reset-left-line h-4.5 w-4.5" />
                    </IconButton>
                  }
                />
                <TooltipContent>{t(($) => $['chat.resetChat'], { ns: 'share' })}</TooltipContent>
              </Tooltip>
            )}
            {currentConversationId && inputsForms.length > 0 && <ViewFormDropdown />}
          </div>
        </div>
        <div className="mx-auto mt-4 flex h-0 w-full max-w-192.25 min-w-0 grow flex-col">
          {!isHideTryNotice && (
            <Alert type="info" className="mb-4 shrink-0">
              <AlertTitle>{t(($) => $['tryApp.tryInfo'], { ns: 'explore' })}</AlertTitle>
              <AlertClose
                aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                onClick={() => setIsHideTryNotice(true)}
              />
            </Alert>
          )}
          <ChatWrapper />
        </div>
      </div>
    </EmbeddedChatbotContext>
  )
}
export default memo(TryApp)
