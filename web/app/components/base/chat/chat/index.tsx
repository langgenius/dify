import type { ComponentType, ReactNode, Ref, RefObject } from 'react'
import type { Theme } from '../embedded-chatbot/theme/theme'
import type { ChatConfig, ChatItem, OnFeedback, OnRegenerate, OnSend } from '../types'
import type { HumanInputFormSubmitData } from './answer/human-input-content/type'
import type { AnswerActionPosition } from './answer/operation'
import type { IChatItem, InputForm } from './type'
import type { SpeechToTextTarget } from '@/app/components/base/voice-input/types'
import type { HumanInputNodeType } from '@/app/components/workflow/nodes/human-input/types'
import type { Node } from '@/app/components/workflow/types'
import type { AppData, ToolIcon } from '@/models/share'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useEffect, useImperativeHandle, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import Answer from './answer'
import ChatInputArea from './chat-input-area'
import { ChatContextProvider } from './context-provider'
import Question from './question'
import TryToAsk from './try-to-ask'
import { useChatLayout } from './use-chat-layout'
import { useStableCallback } from './use-stable-callback'

export type AddChatAnnotationProps = {
  appId: string
  messageId?: string
  query: string
  answer: string
  onAdded: (annotationId: string, authorName: string) => void
}

export type ChatProps = {
  answerActionPosition?: AnswerActionPosition
  isTryApp?: boolean
  readonly?: boolean
  appData?: AppData
  chatList: ChatItem[]
  config?: ChatConfig
  isResponding?: boolean
  noStopResponding?: boolean
  onStopResponding?: () => void
  noChatInput?: boolean
  showRegenerate?: boolean
  onSend?: OnSend
  inputs?: Record<string, unknown>
  inputsForm?: InputForm[]
  onRegenerate?: OnRegenerate
  chatContainerRef?: Ref<HTMLDivElement>
  chatContainerClassName?: string
  chatContainerInnerClassName?: string
  chatFooterClassName?: string
  chatFooterInnerClassName?: string
  suggestedQuestions?: string[]
  onOpenLog?: (item: IChatItem) => void
  canOpenLog?: (item: IChatItem) => boolean
  questionIcon?: ReactNode
  answerIcon?: ReactNode
  allToolIcons?: Record<string, ToolIcon>
  annotationControls?: {
    AddAnnotation?: ComponentType<AddChatAnnotationProps>
    EditAnnotation: ComponentType<{
      appId: string
      annotationId: string
      question: string
      answer: string
      createdAt?: number
      onEdited: (question: string, answer: string) => void
      onRemoved: () => void
    }>
  }
  onAnnotationEdited?: (question: string, answer: string, index: number) => void
  onAnnotationAdded?: (
    annotationId: string,
    authorName: string,
    question: string,
    answer: string,
    index: number,
  ) => void
  onAnnotationRemoved?: (index: number) => void
  chatNode?: ReactNode
  disableFeedback?: boolean
  onFeedback?: OnFeedback
  chatAnswerContainerInner?: string
  hideProcessDetail?: boolean
  theme?: Theme
  switchSibling?: (siblingMessageId: string) => void
  showFeatureBar?: boolean
  showFileUpload?: boolean
  featureBarReadonly?: boolean
  onFeatureBarClick?: (state: boolean) => void
  noSpacing?: boolean
  inputDisabled?: boolean
  disabledInputAction?: ReactNode
  inputRef?: RefObject<HTMLTextAreaElement | null>
  inputPlaceholder?: string
  inputPlaceholderBotName?: string
  sendButtonLabel?: string
  sendButtonLoading?: boolean
  footerNotice?: ReactNode
  footerNoticeTooltip?: ReactNode
  sidebarCollapseState?: boolean
  hideAvatar?: boolean
  sendOnEnter?: boolean
  speechToTextTarget?: SpeechToTextTarget
  onBeforeSpeechToText?: () => Promise<unknown>
  renderMessageFooter?: (item: ChatItem) => ReactNode
  renderLogAnswer?: (item: ChatItem) => ReactNode
  renderAgentContent?: (props: {
    item: ChatItem
    responding?: boolean
    content?: string
    showThoughts?: boolean
  }) => ReactNode
  humanInputFormDisabled?: boolean
  onHumanInputFormSubmit?: (formToken: string, formData: HumanInputFormSubmitData) => Promise<void>
  getHumanInputNodeData?: (nodeID: string) => Node<HumanInputNodeType> | undefined
}

const Chat = ({
  answerActionPosition,
  isTryApp,
  readonly = false,
  appData,
  config,
  onSend,
  inputs,
  inputsForm,
  onRegenerate,
  chatList,
  isResponding,
  noStopResponding,
  onStopResponding,
  noChatInput,
  showRegenerate,
  chatContainerRef: externalChatContainerRef,
  chatContainerClassName,
  chatContainerInnerClassName,
  chatFooterClassName,
  chatFooterInnerClassName,
  suggestedQuestions,
  onOpenLog,
  canOpenLog,
  questionIcon,
  answerIcon,
  annotationControls,
  onAnnotationAdded,
  onAnnotationEdited,
  onAnnotationRemoved,
  chatNode,
  disableFeedback,
  onFeedback,
  chatAnswerContainerInner,
  hideProcessDetail,
  theme,
  switchSibling,
  showFeatureBar,
  showFileUpload,
  featureBarReadonly,
  onFeatureBarClick,
  noSpacing,
  inputDisabled,
  disabledInputAction,
  inputRef,
  inputPlaceholder,
  inputPlaceholderBotName,
  sendButtonLabel,
  sendButtonLoading,
  footerNotice,
  footerNoticeTooltip,
  sidebarCollapseState,
  hideAvatar,
  sendOnEnter,
  speechToTextTarget,
  onBeforeSpeechToText,
  renderAgentContent,
  renderLogAnswer,
  renderMessageFooter,
  humanInputFormDisabled,
  onHumanInputFormSubmit,
  getHumanInputNodeData,
}: ChatProps) => {
  const { t } = useTranslation(['agentV2', 'appDebug'])
  const responseStatusRef = useRef<HTMLDivElement>(null)
  const wasRespondingRef = useRef(false)
  const hasAgentContent = !!renderAgentContent

  // Keep the live region mounted before a response starts. Synchronize only
  // lifecycle transitions, never the streaming answer or elapsed-time counter.
  useEffect(() => {
    const status = responseStatusRef.current
    if (!status) {
      wasRespondingRef.current = false
      return
    }

    const announcement = isResponding
      ? t(($) => $['agentDetail.configure.answer.responseStarted'], { ns: 'agentV2' })
      : wasRespondingRef.current
        ? t(($) => $['agentDetail.configure.answer.responseEnded'], { ns: 'agentV2' })
        : undefined
    if (announcement && status.textContent !== announcement) status.textContent = announcement
    wasRespondingRef.current = !!isResponding
  }, [hasAgentContent, isResponding, t])
  const { chatContainerRef, chatContainerInnerRef, chatFooterRef, chatFooterInnerRef } =
    useChatLayout({
      chatList,
      sidebarCollapseState,
    })

  const stableOnSend = useStableCallback(onSend)
  const stableSwitchSibling = useStableCallback(switchSibling)
  const stableOnHumanInputFormSubmit = useStableCallback(onHumanInputFormSubmit)

  useImperativeHandle(externalChatContainerRef, () => chatContainerRef.current!, [chatContainerRef])

  const hasTryToAsk =
    config?.suggested_questions_after_answer?.enabled &&
    !!suggestedQuestions?.length &&
    stableOnSend

  return (
    <ChatContextProvider
      readonly={readonly}
      config={config}
      chatList={chatList}
      isResponding={isResponding}
      onOpenLog={onOpenLog}
      canOpenLog={canOpenLog}
      questionIcon={questionIcon}
      answerIcon={answerIcon}
      onSend={stableOnSend}
      onRegenerate={onRegenerate}
      showRegenerate={showRegenerate}
      annotationControls={annotationControls}
      onAnnotationAdded={onAnnotationAdded}
      onAnnotationEdited={onAnnotationEdited}
      onAnnotationRemoved={onAnnotationRemoved}
      disableFeedback={disableFeedback}
      onFeedback={onFeedback}
      getHumanInputNodeData={getHumanInputNodeData}
    >
      {hasAgentContent && (
        <div ref={responseStatusRef} role="status" aria-atomic="true" className="sr-only" />
      )}
      <div data-testid="chat-root" className={cn('relative h-full', isTryApp && 'flex flex-col')}>
        <div
          data-testid="chat-container"
          ref={chatContainerRef}
          className={cn(
            'relative h-full overflow-x-hidden overflow-y-auto',
            isTryApp && 'h-0 grow',
            chatContainerClassName,
          )}
        >
          {chatNode}
          <div
            ref={chatContainerInnerRef}
            className={cn(
              'w-full',
              !noSpacing && 'px-8',
              chatContainerInnerClassName,
              isTryApp && 'px-0',
            )}
          >
            {chatList.map((item, index) => {
              if (item.isAnswer) {
                const isLast = item.id === chatList.at(-1)?.id
                return (
                  <Answer
                    answerActionPosition={answerActionPosition}
                    appData={appData}
                    key={item.id}
                    item={item}
                    question={chatList[index - 1]?.content ?? ''}
                    index={index}
                    config={config}
                    answerIcon={answerIcon}
                    responding={isLast && isResponding}
                    chatAnswerContainerInner={chatAnswerContainerInner}
                    hideProcessDetail={hideProcessDetail}
                    noChatInput={noChatInput}
                    switchSibling={stableSwitchSibling}
                    hideAvatar={hideAvatar}
                    renderAgentContent={renderAgentContent}
                    renderLogAnswer={renderLogAnswer}
                    renderMessageFooter={renderMessageFooter}
                    humanInputFormDisabled={humanInputFormDisabled}
                    onHumanInputFormSubmit={stableOnHumanInputFormSubmit}
                  />
                )
              }
              return (
                <Question
                  key={item.id}
                  item={item}
                  questionIcon={questionIcon}
                  theme={theme}
                  enableEdit={config?.questionEditEnable}
                  switchSibling={stableSwitchSibling}
                  hideAvatar={hideAvatar}
                />
              )
            })}
          </div>
        </div>
        <div
          data-testid="chat-footer"
          className={cn(
            'pointer-events-none absolute bottom-0 z-10 flex justify-center bg-chat-input-mask',
            (hasTryToAsk || !noChatInput || !noStopResponding) && chatFooterClassName,
          )}
          ref={chatFooterRef}
        >
          <div
            ref={chatFooterInnerRef}
            className={cn(
              'pointer-events-none relative',
              chatFooterInnerClassName,
              isTryApp && 'px-0',
            )}
          >
            {!noStopResponding && isResponding && (
              <div data-testid="stop-responding-container" className="mb-2 flex justify-center">
                <Button
                  className="pointer-events-auto bg-components-panel-bg text-components-button-secondary-text inset-ring-components-panel-border"
                  onClick={onStopResponding}
                >
                  <div className="i-custom-vender-solid-mediaAndDevices-stop-circle h-3.5 w-3.5" />
                  <span className="text-xs font-normal">
                    {t(($) => $['operation.stopResponding'], { ns: 'appDebug' })}
                  </span>
                </Button>
              </div>
            )}
            {hasTryToAsk && (
              <TryToAsk suggestedQuestions={suggestedQuestions} onSend={stableOnSend} />
            )}
            {!noChatInput && (
              <ChatInputArea
                botName={inputPlaceholderBotName || appData?.site?.title || 'Bot'}
                customPlaceholder={inputPlaceholder ?? appData?.site?.input_placeholder}
                disabled={inputDisabled}
                disabledInputAction={disabledInputAction}
                inputRef={inputRef}
                showFeatureBar={showFeatureBar}
                showFileUpload={showFileUpload}
                featureBarReadonly={featureBarReadonly}
                featureBarDisabled={isResponding}
                onFeatureBarClick={onFeatureBarClick}
                visionConfig={config?.file_upload}
                speechToTextConfig={config?.speech_to_text}
                speechToTextTarget={speechToTextTarget}
                onBeforeSpeechToText={onBeforeSpeechToText}
                onSend={stableOnSend}
                inputs={inputs}
                inputsForm={inputsForm}
                theme={theme}
                isResponding={isResponding}
                readonly={readonly}
                sendButtonLabel={sendButtonLabel}
                sendButtonLoading={sendButtonLoading}
                footerNotice={footerNotice}
                footerNoticeTooltip={footerNoticeTooltip}
                sendOnEnter={sendOnEnter}
              />
            )}
          </div>
        </div>
      </div>
    </ChatContextProvider>
  )
}

export default memo(Chat)
