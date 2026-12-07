import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import * as React from 'react'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useFeatures } from '@/app/components/base/features/hooks'
import VoiceSettings from '@/app/components/base/features/new-feature-panel/text-to-speech/voice-settings'

type Props = Readonly<{
  isChatMode?: boolean
  showFileUpload?: boolean
  disabled?: boolean
  onFeatureBarClick?: (state: boolean) => void
  hideEditEntrance?: boolean
}>

const FeatureBar = ({
  isChatMode = true,
  showFileUpload = true,
  disabled,
  onFeatureBarClick,
  hideEditEntrance = false,
}: Props) => {
  const { t } = useTranslation(['appDebug', 'fileUpload'])
  const features = useFeatures((s) => s.features)
  const [modalOpen, setModalOpen] = useState(false)

  const noFeatureEnabled = useMemo(() => {
    // completion app citation is always true but not enabled for setting
    const data = {
      ...features,
      citation: { enabled: isChatMode ? features.citation?.enabled : false },
      file: showFileUpload ? features.file! : { enabled: false },
    }
    return !Object.values(data).some((f) => f.enabled)
  }, [features, isChatMode, showFileUpload])

  return (
    <div className="m-1 mt-0 -translate-y-2 rounded-b-[10px] border-s border-e border-b border-components-panel-border-subtle bg-util-colors-indigo-indigo-50 px-2.5 py-2 pt-4">
      {noFeatureEnabled && (
        <button
          type="button"
          disabled={disabled || hideEditEntrance}
          className="flex items-end gap-1"
          onClick={() => onFeatureBarClick?.(true)}
        >
          <span aria-hidden="true" className="i-ri-apps-2-add-line size-3.5 text-text-accent" />
          <div className="body-xs-medium text-text-accent">
            {t(($) => $['feature.bar.empty'], { ns: 'appDebug' })}
          </div>
          <span aria-hidden="true" className="i-ri-arrow-right-line size-3.5 text-text-accent" />
        </button>
      )}
      {!noFeatureEnabled && (
        <div className="flex items-center gap-2">
          <div className="flex shrink-0 items-center gap-0.5">
            {!!features.moreLikeThis?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-blue-light-blue-light-500 p-1 shadow-xs">
                      <span
                        aria-hidden="true"
                        className="i-ri-sparkling-fill size-3.5 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.moreLikeThis.title'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
            {!!features.opening?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-blue-light-blue-light-500 p-1 shadow-xs">
                      <span
                        aria-hidden
                        className="i-custom-vender-features-love-message size-3.5 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.conversationOpener.title'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
            {!!features.moderation?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-text-success p-1 shadow-xs">
                      <span
                        aria-hidden
                        className="i-custom-vender-features-content-moderation size-3.5 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.moderation.title'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
            {!!features.speech2text?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-violet-violet-600 p-1 shadow-xs">
                      <span
                        aria-hidden
                        className="i-custom-vender-features-microphone-01 size-3.5 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.speechToText.title'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
            {!!features.text2speech?.enabled && (
              <VoiceSettings
                placementLeft={false}
                open={modalOpen && !disabled}
                onOpen={setModalOpen}
              >
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <div
                        className={cn(
                          'shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-violet-violet-600 p-1 shadow-xs',
                          !disabled && 'cursor-pointer',
                        )}
                      >
                        <span
                          aria-hidden
                          className="i-custom-vender-features-text-to-audio size-3.5 text-text-primary-on-surface"
                        />
                      </div>
                    }
                  />
                  <TooltipContent>
                    {t(($) => $['feature.textToSpeech.title'], { ns: 'appDebug' })}
                  </TooltipContent>
                </Tooltip>
              </VoiceSettings>
            )}
            {showFileUpload && !!features.file?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-blue-blue-600 p-1 shadow-xs">
                      <span
                        aria-hidden
                        className="i-custom-vender-features-folder-upload size-3.5 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.fileUpload.title'], { ns: 'fileUpload' })}
                </TooltipContent>
              </Tooltip>
            )}
            {!!features.suggested?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-blue-light-blue-light-500 p-1 shadow-xs">
                      <span
                        aria-hidden
                        className="i-custom-vender-features-virtual-assistant size-3.5 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.suggestedQuestionsAfterAnswer.title'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
            {isChatMode && !!features.citation?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-warning-warning-500 p-1 shadow-xs">
                      <span
                        aria-hidden
                        className="i-custom-vender-features-citations size-4 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.citation.title'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
            {isChatMode && !!features.annotationReply?.enabled && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="shrink-0 rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-indigo-indigo-600 p-1 shadow-xs">
                      <span
                        aria-hidden
                        className="i-custom-vender-features-message-fast size-3.5 text-text-primary-on-surface"
                      />
                    </div>
                  }
                />
                <TooltipContent>
                  {t(($) => $['feature.annotation.title'], { ns: 'appDebug' })}
                </TooltipContent>
              </Tooltip>
            )}
          </div>
          <div className="grow body-xs-regular text-text-tertiary">
            {t(($) => $['feature.bar.enableText'], { ns: 'appDebug' })}
          </div>
          {!hideEditEntrance && (
            <Button
              className="shrink-0"
              variant="ghost-accent"
              disabled={disabled}
              size="small"
              onClick={() => onFeatureBarClick?.(true)}
            >
              <div>{t(($) => $['feature.bar.manage'], { ns: 'appDebug' })}</div>
              <span
                aria-hidden="true"
                className="i-ri-arrow-right-line size-3.5 text-text-accent"
              />
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

export default FeatureBar
