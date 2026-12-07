'use client'
import type { TrialAppDetailResponse } from '@dify/contracts/api/console/trial-apps/types.gen'
import type { FC } from 'react'
import type { EmbeddedChatbotContextValue } from '@/app/components/base/chat/embedded-chatbot/context'
import { Alert, AlertClose, AlertTitle } from '@langgenius/dify-ui/alert'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useBoolean } from 'ahooks'
import * as React from 'react'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import ChatWrapper from '@/app/components/base/chat/embedded-chatbot/chat-wrapper'
import { EmbeddedChatbotContext } from '@/app/components/base/chat/embedded-chatbot/context'
import { useEmbeddedChatbot } from '@/app/components/base/chat/embedded-chatbot/hooks'
import ViewFormDropdown from '@/app/components/base/chat/embedded-chatbot/inputs-form/view-form-dropdown'
import { createTheme } from '@/app/components/base/chat/embedded-chatbot/theme/theme'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { AppSourceType } from '@/service/share'

type Props = Readonly<{
  appId: string
  appDetail: TrialAppDetailResponse
  className: string
}>

const TryApp: FC<Props> = ({ appId, appDetail, className }) => {
  const { t } = useTranslation(['explore', 'share', 'common'])
  const isBelowSm = useMediaQuery('(width < 40rem)', {})
  const { removeConversationIdInfo, ...chatData } = useEmbeddedChatbot(AppSourceType.tryApp, appId)
  const theme = createTheme(
    chatData.appData?.site?.chat_color_theme ?? null,
    chatData.appData?.site?.chat_color_theme_inverted ?? false,
  )
  const currentConversationId = chatData.currentConversationId
  const inputsForms = chatData.inputsForms
  useEffect(() => {
    if (appId) removeConversationIdInfo()
  }, [appId, removeConversationIdInfo])
  const [isHideTryNotice, { setTrue: hideTryNotice }] = useBoolean(false)

  const handleNewConversation = () => {
    removeConversationIdInfo()
    chatData.handleNewConversation()
  }
  return (
    <ContextSelectorProvider
      context={EmbeddedChatbotContext}
      value={
        {
          ...chatData,
          disableFeedback: true,
          isBelowSm,
          theme,
        } as EmbeddedChatbotContextValue
      }
    >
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
                onClick={hideTryNotice}
              />
            </Alert>
          )}
          <ChatWrapper />
        </div>
      </div>
    </ContextSelectorProvider>
  )
}
export default React.memo(TryApp)
