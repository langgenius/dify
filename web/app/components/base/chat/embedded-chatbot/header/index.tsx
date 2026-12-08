import type { ReactNode } from 'react'
import type { Theme } from '../theme/theme'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useSuspenseQuery } from '@tanstack/react-query'
import { memo, useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ViewFormDropdown from '@/app/components/base/chat/embedded-chatbot/inputs-form/view-form-dropdown'
import { DifyLogo } from '@/app/components/base/logo/dify-logo'
import WebAppConnectionControls from '@/app/components/share/connections/webapp-connection-controls'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { isClient } from '@/utils/client'
import { useEmbeddedChatbotContext } from '../context'
import { CssTransform } from '../theme/utils'

type IHeaderProps = {
  isBelowSm?: boolean
  allowResetChat?: boolean
  customerIcon?: ReactNode
  title: string
  theme?: Theme
  onCreateNewChat?: () => void
}
const Header = ({
  isBelowSm,
  allowResetChat,
  customerIcon,
  title,
  theme,
  onCreateNewChat,
}: IHeaderProps) => {
  const { t } = useTranslation(['share'])
  const { appData, currentConversationId, inputsForms, allInputsHidden, isResponding } =
    useEmbeddedChatbotContext()

  const isIframe = isClient ? window.self !== window.top : false
  const [parentOrigin, setParentOrigin] = useState('')
  const [showToggleExpandButton, setShowToggleExpandButton] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())

  const handleMessageReceived = useCallback(
    (event: MessageEvent) => {
      if (event.source !== window.parent || event.data?.type !== 'dify-chatbot-config') return
      const payload = event.data.payload
      if (
        typeof payload?.isToggledByButton !== 'boolean' ||
        typeof payload?.isDraggable !== 'boolean'
      )
        return
      let currentParentOrigin = parentOrigin
      if (!currentParentOrigin && event.data.type === 'dify-chatbot-config') {
        currentParentOrigin = event.origin
        setParentOrigin(event.origin)
      }
      if (event.origin !== currentParentOrigin) return
      if (event.data.type === 'dify-chatbot-config')
        setShowToggleExpandButton(
          event.data.payload.isToggledByButton && !event.data.payload.isDraggable,
        )
    },
    [parentOrigin],
  )

  useEffect(() => {
    if (!isIframe) return

    const listener = (event: MessageEvent) => handleMessageReceived(event)
    window.addEventListener('message', listener)

    // Security: Use document.referrer to get parent origin
    const targetOrigin = document.referrer ? new URL(document.referrer).origin : '*'
    window.parent.postMessage({ type: 'dify-chatbot-iframe-ready' }, targetOrigin)

    return () => window.removeEventListener('message', listener)
  }, [isIframe, handleMessageReceived])

  const handleToggleExpand = useCallback(() => {
    if (!isIframe || !showToggleExpandButton) return
    setExpanded(!expanded)
    window.parent.postMessage(
      {
        type: 'dify-chatbot-expand-change',
      },
      parentOrigin,
    )
  }, [isIframe, parentOrigin, showToggleExpandButton, expanded])

  if (!isBelowSm) {
    return (
      <div className="flex h-14 shrink-0 items-center justify-end p-3">
        <div className="flex items-center gap-1">
          <WebAppConnectionControls isResponding={isResponding} />
          {/* powered by */}
          <div className="shrink-0">
            {!appData?.custom_config?.remove_webapp_brand && (
              <div className={cn('flex shrink-0 items-center gap-1.5 px-2')}>
                <div className="system-2xs-medium-uppercase text-text-tertiary">
                  {t(($) => $['chat.poweredBy'], { ns: 'share' })}
                </div>
                {systemFeatures.branding.enabled && systemFeatures.branding.workspace_logo ? (
                  <img
                    src={systemFeatures.branding.workspace_logo}
                    alt="logo"
                    className="block h-5 w-auto"
                  />
                ) : appData?.custom_config?.replace_webapp_logo ? (
                  <img
                    src={`${appData?.custom_config?.replace_webapp_logo}`}
                    alt="logo"
                    className="block h-5 w-auto"
                  />
                ) : (
                  <DifyLogo alt="Dify" size="small" />
                )}
              </div>
            )}
          </div>
          {currentConversationId && (
            <Separator decorative orientation="vertical" className="mx-2 h-3.5" />
          )}
          {showToggleExpandButton && (
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    size="lg"
                    aria-label={
                      expanded
                        ? t(($) => $['chat.collapse'], { ns: 'share' })
                        : t(($) => $['chat.expand'], { ns: 'share' })
                    }
                    onClick={handleToggleExpand}
                  >
                    {expanded ? (
                      <div
                        className="i-ri-collapse-diagonal-2-line h-4.5 w-4.5"
                        aria-hidden="true"
                      />
                    ) : (
                      <div className="i-ri-expand-diagonal-2-line h-4.5 w-4.5" aria-hidden="true" />
                    )}
                  </IconButton>
                }
              />
              <TooltipContent>
                {expanded
                  ? t(($) => $['chat.collapse'], { ns: 'share' })
                  : t(($) => $['chat.expand'], { ns: 'share' })}
              </TooltipContent>
            </Tooltip>
          )}
          {currentConversationId && allowResetChat && (
            <Tooltip>
              <TooltipTrigger
                render={
                  <IconButton
                    size="lg"
                    aria-label={t(($) => $['chat.resetChat'], { ns: 'share' })}
                    onClick={onCreateNewChat}
                  >
                    <div className="i-ri-reset-left-line h-4.5 w-4.5" aria-hidden="true" />
                  </IconButton>
                }
              />
              <TooltipContent>{t(($) => $['chat.resetChat'], { ns: 'share' })}</TooltipContent>
            </Tooltip>
          )}
          {currentConversationId && inputsForms.length > 0 && !allInputsHidden && (
            <ViewFormDropdown />
          )}
        </div>
      </div>
    )
  }

  return (
    <div
      className="flex h-14 shrink-0 items-center justify-between px-3"
      style={{
        ...CssTransform(theme?.backgroundHeaderColorStyle ?? ''),
        ...CssTransform(theme?.headerBorderBottomStyle ?? ''),
      }}
    >
      <div className="flex grow items-center space-x-3">
        {customerIcon}
        <div
          className="truncate system-md-semibold"
          style={CssTransform(theme?.colorFontOnHeaderStyle ?? '')}
        >
          {title}
        </div>
      </div>
      <div className="flex items-center gap-1">
        <WebAppConnectionControls isResponding={isResponding} />
        {showToggleExpandButton && (
          <Tooltip>
            <TooltipTrigger
              render={
                <IconButton
                  size="lg"
                  aria-label={
                    expanded
                      ? t(($) => $['chat.collapse'], { ns: 'share' })
                      : t(($) => $['chat.expand'], { ns: 'share' })
                  }
                  onClick={handleToggleExpand}
                >
                  {expanded ? (
                    <div
                      className={cn(
                        'i-ri-collapse-diagonal-2-line h-4.5 w-4.5',
                        theme?.colorPathOnHeader,
                      )}
                      aria-hidden="true"
                    />
                  ) : (
                    <div
                      className={cn(
                        'i-ri-expand-diagonal-2-line h-4.5 w-4.5',
                        theme?.colorPathOnHeader,
                      )}
                      aria-hidden="true"
                    />
                  )}
                </IconButton>
              }
            />
            <TooltipContent>
              {expanded
                ? t(($) => $['chat.collapse'], { ns: 'share' })
                : t(($) => $['chat.expand'], { ns: 'share' })}
            </TooltipContent>
          </Tooltip>
        )}
        {currentConversationId && allowResetChat && (
          <Tooltip>
            <TooltipTrigger
              render={
                <IconButton
                  size="lg"
                  aria-label={t(($) => $['chat.resetChat'], { ns: 'share' })}
                  onClick={onCreateNewChat}
                >
                  <div
                    className={cn('i-ri-reset-left-line h-4.5 w-4.5', theme?.colorPathOnHeader)}
                    aria-hidden="true"
                  />
                </IconButton>
              }
            />
            <TooltipContent>{t(($) => $['chat.resetChat'], { ns: 'share' })}</TooltipContent>
          </Tooltip>
        )}
        {currentConversationId && inputsForms.length > 0 && !allInputsHidden && (
          <ViewFormDropdown iconColor={theme?.colorPathOnHeader} />
        )}
      </div>
    </div>
  )
}

export default memo(Header)
