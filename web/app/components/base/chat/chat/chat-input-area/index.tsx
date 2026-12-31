import type { ReactNode, RefObject } from 'react'
import type { Theme } from '../../embedded-chatbot/theme/theme'
import type { EnableType, OnSend } from '../../types'
import type { InputForm } from '../type'
import type { FileUpload } from '@/app/components/base/features/types'
import type { SpeechToTextTarget } from '@/app/components/base/voice-input/types'
import { cn } from '@langgenius/dify-ui/cn'
import { FileDrop } from '@langgenius/dify-ui/file-drop'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { noop } from 'es-toolkit/function'
import { decode } from 'html-entities'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import FeatureBar from '@/app/components/base/features/new-feature-panel/feature-bar'
import { FileListInChatInput } from '@/app/components/base/file-uploader/file-uploader-in-chat-input/file-list'
import { useFile } from '@/app/components/base/file-uploader/hooks'
import { FileContextProvider } from '@/app/components/base/file-uploader/provider'
import { useStore as useFilesStore, useFileStore } from '@/app/components/base/file-uploader/store'
import VoiceInput from '@/app/components/base/voice-input'
import { toast } from '@/app/notifications'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { TransferMethod } from '@/types/app'
import { getChatInputDraft, setChatInputDraft } from '../../storage'
import { useCheckInputsForms } from '../check-input-forms-hooks'
import { useTextAreaHeight } from './hooks'
import Operation from './operation'

const DRAFT_PERSISTENCE_DELAY = 300

function isMicrophonePermissionDenied(error: unknown) {
  return error instanceof DOMException && error.name === 'NotAllowedError'
}

type ChatInputAreaProps = {
  readonly?: boolean
  botName?: string
  customPlaceholder?: string
  inputLabel?: string
  showFeatureBar?: boolean
  showFileUpload?: boolean
  featureBarReadonly?: boolean
  featureBarDisabled?: boolean
  onFeatureBarClick?: (state: boolean) => void
  visionConfig?: FileUpload
  speechToTextConfig?: EnableType
  speechToTextTarget?: SpeechToTextTarget
  onBeforeSpeechToText?: () => Promise<unknown>
  onSend?: OnSend
  inputs?: Record<string, unknown>
  inputsForm?: InputForm[]
  theme?: Theme | null
  isResponding?: boolean
  disabled?: boolean
  disabledInputAction?: ReactNode
  inputRef?: RefObject<HTMLTextAreaElement | null>
  sendButtonLabel?: string
  sendButtonLoading?: boolean
  footerNotice?: ReactNode
  footerNoticeTooltip?: ReactNode
  autoFocus?: boolean
  draftKey?: string
  migrateDraft?: boolean
  /**
   * Controls whether pressing Enter sends the message.
   * - true (default): Enter sends, Shift+Enter inserts newline
   * - false: Enter inserts newline, Shift+Enter sends
   * Useful for CJK (Japanese/Korean/Chinese) IME users who expect Enter to insert newlines.
   */
  sendOnEnter?: boolean
}
const ChatInputArea = ({
  readonly,
  botName,
  customPlaceholder,
  inputLabel,
  showFeatureBar,
  showFileUpload,
  featureBarReadonly,
  featureBarDisabled,
  onFeatureBarClick,
  visionConfig = { enabled: false },
  speechToTextConfig = { enabled: true },
  speechToTextTarget,
  onBeforeSpeechToText,
  onSend,
  inputs = {},
  inputsForm = [],
  theme,
  isResponding,
  disabled,
  disabledInputAction,
  inputRef,
  sendButtonLabel,
  sendButtonLoading,
  footerNotice,
  footerNoticeTooltip,
  autoFocus = true,
  draftKey,
  migrateDraft = false,
  sendOnEnter = true,
}: ChatInputAreaProps) => {
  const footerNoticeLabelId = useId()
  const textareaId = useId()

  const { t } = useTranslation(['appDebug', 'common', 'datasetCreation'])
  const describeRequestError = useRequestErrorDescriber()
  const {
    wrapperRef,
    textareaRef,
    textValueRef,
    holdSpaceRef,
    handleTextareaResize,
    isMultipleLine,
  } = useTextAreaHeight()
  const [query, setQuery] = useState(() => getChatInputDraft(draftKey))
  const [prevDraftKey, setPrevDraftKey] = useState(draftKey)
  if (prevDraftKey !== draftKey) {
    setPrevDraftKey(draftKey)
    if (!migrateDraft) setQuery(getChatInputDraft(draftKey))
  }
  const queryRef = useRef(query)
  const previousDraftKeyRef = useRef(draftKey)
  const canSend = !disabled && !readonly && !!query.trim()
  const isFeatureBarReadonly = featureBarReadonly ?? readonly
  const [showVoiceInput, setShowVoiceInput] = useState(false)
  if ((disabled || readonly) && showVoiceInput) setShowVoiceInput(false)
  const filesStore = useFileStore()
  const fileCount = useFilesStore((state) => state.files.length)
  const { handleClipboardPasteFile, handleLocalFileUpload } = useFile(visionConfig, false)
  const { checkInputsForm } = useCheckInputsForms()
  const historyRef = useRef([''])
  const [currentIndex, setCurrentIndex] = useState(-1)
  const isComposingRef = useRef(false)
  const compositionEndTimeout = useTimeout()
  const textareaResizeTimeout = useTimeout()
  const draftPersistenceTimeout = useTimeout()
  const voiceInputReturnFocusRef = useRef<HTMLElement | null>(null)
  const voiceInputCompletedRef = useRef(false)
  const persistDraft = (draft: string) => {
    draftPersistenceTimeout.clear()
    setChatInputDraft(draftKey, draft)
  }
  const scheduleDraftPersistence = (draft: string) => {
    draftPersistenceTimeout.clear()
    if (!draftKey) return

    draftPersistenceTimeout.start(DRAFT_PERSISTENCE_DELAY, () => {
      setChatInputDraft(draftKey, draft)
    })
  }
  const handleQueryChange = (value: string) => {
    queryRef.current = value
    setQuery(value)
    scheduleDraftPersistence(value)
    textareaResizeTimeout.start(0, handleTextareaResize)
  }
  useEffect(() => {
    const previousDraftKey = previousDraftKeyRef.current
    if (previousDraftKey !== draftKey) {
      if (migrateDraft) {
        setChatInputDraft(previousDraftKey, '')
        draftPersistenceTimeout.clear()
        setChatInputDraft(draftKey, queryRef.current)
      } else {
        queryRef.current = getChatInputDraft(draftKey)
        filesStore.getState().setFiles([])
      }
      previousDraftKeyRef.current = draftKey
    }
    const handlePageHide = () => {
      draftPersistenceTimeout.clear()
      setChatInputDraft(draftKey, queryRef.current)
    }
    window.addEventListener('pagehide', handlePageHide)

    return () => {
      window.removeEventListener('pagehide', handlePageHide)
      draftPersistenceTimeout.clear()
      setChatInputDraft(draftKey, queryRef.current)
    }
  }, [draftKey, draftPersistenceTimeout, filesStore, migrateDraft])
  const resetAcceptedMessage = (
    acceptedQuery: string,
    acceptedFiles: ReturnType<typeof filesStore.getState>['files'],
  ) => {
    const { files, setFiles } = filesStore.getState()
    if (queryRef.current === acceptedQuery) {
      handleQueryChange('')
      persistDraft('')
    }
    if (files === acceptedFiles) setFiles([])
  }
  const handleSend = () => {
    if (!canSend) return

    if (isResponding) {
      toast.info(t(($) => $['errorMessage.waitForResponse'], { ns: 'appDebug' }))
      return
    }
    if (onSend) {
      const { files } = filesStore.getState()
      if (
        files.some((item) => item.transferMethod === TransferMethod.local_file && !item.uploadedId)
      ) {
        toast.info(t(($) => $['errorMessage.waitForFileUpload'], { ns: 'appDebug' }))
        return
      }
      if (checkInputsForm(inputs, inputsForm)) {
        const sendResult = onSend(query, files)
        if (sendResult instanceof Promise) {
          sendResult
            .then((accepted) => {
              if (accepted !== false) resetAcceptedMessage(query, files)
            })
            .catch(noop)
          return
        }

        if (sendResult !== false) resetAcceptedMessage(query, files)
      }
    }
  }
  const handleCompositionStart = () => {
    compositionEndTimeout.clear()
    isComposingRef.current = true
  }
  const handleCompositionEnd = () => {
    // safari or some browsers will trigger compositionend before keydown.
    // delay 50ms for safari.
    compositionEndTimeout.start(50, () => {
      isComposingRef.current = false
    })
  }
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (disabled) return
    // Determine if this key combo should trigger send:
    // sendOnEnter=true (default): Enter sends, Shift+Enter inserts newline
    // sendOnEnter=false: Shift+Enter sends, Enter inserts newline
    const isSendCombo = sendOnEnter
      ? e.key === 'Enter' && !e.shiftKey
      : e.key === 'Enter' && e.shiftKey
    if (isSendCombo && !e.nativeEvent.isComposing) {
      // if isComposing, exit
      if (isComposingRef.current) return
      e.preventDefault()
      handleQueryChange(query.replace(/\n$/, ''))
      historyRef.current.push(query)
      setCurrentIndex(historyRef.current.length)
      handleSend()
    } else if (e.key === 'ArrowUp' && !e.shiftKey && !e.nativeEvent.isComposing && e.metaKey) {
      // When the cmd + up key is pressed, output the previous element
      if (currentIndex > 0) {
        setCurrentIndex(currentIndex - 1)
        handleQueryChange(historyRef.current[currentIndex - 1]!)
      }
    } else if (e.key === 'ArrowDown' && !e.shiftKey && !e.nativeEvent.isComposing && e.metaKey) {
      // When the cmd + down key is pressed, output the next element
      if (currentIndex < historyRef.current.length - 1) {
        setCurrentIndex(currentIndex + 1)
        handleQueryChange(historyRef.current[currentIndex + 1]!)
      } else if (currentIndex === historyRef.current.length - 1) {
        // If it is the last element, clear the input box
        setCurrentIndex(historyRef.current.length)
        handleQueryChange('')
      }
    }
  }
  const handleShowVoiceInput = () => {
    if (disabled || readonly) return
    const textareaElement = textareaRef.current
    if (textareaElement) {
      const activeElement = textareaElement.ownerDocument.activeElement
      voiceInputReturnFocusRef.current =
        activeElement instanceof HTMLElement && activeElement !== textareaElement.ownerDocument.body
          ? activeElement
          : textareaElement
    }
    voiceInputCompletedRef.current = false
    setShowVoiceInput(true)
  }
  const handleVoiceInputStartError = (error: unknown) => {
    toast.error(
      t(
        ($) => $[isMicrophonePermissionDenied(error) ? 'voiceInput.notAllow' : 'api.actionFailed'],
        { ns: 'common' },
      ),
    )
  }
  const handleVoiceInputError = (error?: unknown) => {
    toast.error(
      describeRequestError(
        error,
        t(($) => $['api.actionFailed'], { ns: 'common' }),
      ),
    )
  }
  const handleHideVoiceInput = () => {
    setShowVoiceInput(false)
  }
  const shouldAutoFocusRef = useRef(Boolean(autoFocus && !disabled))
  useLayoutEffect(() => {
    if (shouldAutoFocusRef.current) textareaRef.current?.focus()
  }, [textareaRef])

  useLayoutEffect(() => {
    const returnFocusElement = voiceInputReturnFocusRef.current
    if (showVoiceInput || !returnFocusElement) return

    const voiceInputCompleted = voiceInputCompletedRef.current
    voiceInputReturnFocusRef.current = null
    voiceInputCompletedRef.current = false
    const textareaElement = textareaRef.current
    if (!textareaElement) return
    const activeElement = textareaElement.ownerDocument.activeElement
    if (activeElement !== textareaElement.ownerDocument.body && activeElement !== textareaElement)
      return

    if (voiceInputCompleted) {
      textareaElement.focus({ preventScroll: true })
      const caretPosition = textareaElement.value.length
      textareaElement.setSelectionRange(caretPosition, caretPosition)
      return
    }
    if (activeElement === textareaElement) return

    const elementToFocus = returnFocusElement.isConnected ? returnFocusElement : textareaElement
    elementToFocus.focus({ preventScroll: true })
  }, [showVoiceInput, textareaRef])
  const handleVoiceInputConverted = (text: string) => {
    voiceInputCompletedRef.current = true
    handleQueryChange(text)
  }
  const operation = (
    <Operation
      ref={holdSpaceRef}
      readonly={readonly}
      fileConfig={visionConfig}
      speechToTextConfig={speechToTextConfig}
      onShowVoiceInput={speechToTextTarget ? handleShowVoiceInput : undefined}
      onSend={handleSend}
      sendButtonLabel={sendButtonLabel}
      sendButtonLoading={sendButtonLoading}
      disabled={disabled}
      sendDisabled={!canSend}
      theme={theme}
    />
  )
  const shouldShowFooterNotice = footerNotice !== undefined && footerNotice !== null
  const shouldShowFooterNoticeTooltip =
    footerNoticeTooltip !== undefined && footerNoticeTooltip !== null
  const fileLimit = visionConfig.number_limits
  const multipleFiles = !!fileLimit && fileLimit > 1
  return (
    <>
      <FileDrop
        disabled={disabled || !visionConfig.enabled || (!!fileLimit && fileCount >= fileLimit)}
        multiple={multipleFiles}
        maxFiles={fileLimit ? fileLimit - fileCount : undefined}
        onFilesSelect={(dropped) => dropped.forEach(handleLocalFileUpload)}
        onFilesReject={() => {
          if (!multipleFiles)
            toast.error(t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' }))
        }}
        className={cn(
          'pointer-events-auto relative z-10 overflow-hidden rounded-xl border border-components-chat-input-border bg-components-panel-bg-blur pb-2.25 shadow-md data-dragging:border-dashed data-dragging:border-components-option-card-option-selected-border',
          disabled && 'pointer-events-none border-components-panel-border opacity-50 shadow-none',
        )}
      >
        <div className="px-2.25 pt-2.25">
          <FileListInChatInput fileConfig={visionConfig} disabled={disabled} />
        </div>
        <div className="relative max-h-39.5 overflow-x-hidden overflow-y-auto px-2.25">
          <div ref={wrapperRef} className="flex items-center justify-between">
            <div className="relative flex w-full min-w-0 grow items-center">
              <div
                ref={textValueRef}
                className="pointer-events-none invisible absolute size-auto p-1 body-lg-regular leading-6 whitespace-pre"
              >
                {query}
              </div>
              {inputLabel && (
                <label htmlFor={textareaId} className="sr-only">
                  {inputLabel}
                </label>
              )}
              <textarea
                id={textareaId}
                ref={(ref) => {
                  textareaRef.current = ref ?? undefined
                  if (inputRef) inputRef.current = ref
                }}
                rows={2}
                className="block field-sizing-content min-h-8 w-full min-w-0 resize-none bg-transparent p-1 body-lg-regular leading-6 text-text-primary outline-hidden"
                placeholder={
                  !readonly && customPlaceholder?.trim()
                    ? customPlaceholder
                    : decode(
                        t(
                          ($) =>
                            $[readonly ? 'chat.inputDisabledPlaceholder' : 'chat.inputPlaceholder'],
                          { ns: 'common', botName: botName ?? '' },
                        ),
                      )
                }
                value={query}
                onChange={(e) => {
                  if (!disabled) handleQueryChange(e.target.value)
                }}
                onKeyDown={handleKeyDown}
                onCompositionStart={handleCompositionStart}
                onCompositionEnd={handleCompositionEnd}
                onPaste={disabled ? undefined : handleClipboardPasteFile}
                readOnly={readonly}
                disabled={disabled}
              />
            </div>
            {!isMultipleLine && operation}
          </div>
        </div>
        {showVoiceInput && speechToTextTarget && (
          <div className="px-2.25">
            <VoiceInput
              target={speechToTextTarget}
              onCancel={handleHideVoiceInput}
              onBeforeTranscribe={onBeforeSpeechToText}
              onConverted={handleVoiceInputConverted}
              onError={handleVoiceInputError}
              onStartError={handleVoiceInputStartError}
            />
          </div>
        )}
        {isMultipleLine && <div className="px-2.25">{operation}</div>}
        {disabled && disabledInputAction ? (
          <div className="pointer-events-auto absolute inset-0">{disabledInputAction}</div>
        ) : null}
      </FileDrop>
      {shouldShowFooterNotice && (
        <div className="m-1 mt-0 -translate-y-2 rounded-b-[10px] border-s border-e border-b border-components-panel-border-subtle bg-util-colors-indigo-indigo-50 px-2.5 py-2 pt-4">
          <div className="flex items-center gap-1">
            <div
              id={footerNoticeLabelId}
              className="min-w-0 flex-1 body-xs-medium text-text-accent"
            >
              {footerNotice}
            </div>
            {shouldShowFooterNoticeTooltip && (
              <Infotip>
                <InfotipTrigger
                  aria-labelledby={footerNoticeLabelId}
                  // oxlint-disable-next-line shadcn/no-restyle -- The footer notice keeps its 20px hover surface on the accent banner.
                  className="ms-auto size-5 rounded-md text-text-accent hover:bg-state-base-hover hover:text-text-accent"
                  iconVariant="information"
                />
                <InfotipContent aria-labelledby={footerNoticeLabelId} className="max-w-80">
                  {footerNoticeTooltip}
                </InfotipContent>
              </Infotip>
            )}
          </div>
        </div>
      )}
      {showFeatureBar && (
        <div className="pointer-events-auto">
          <FeatureBar
            showFileUpload={showFileUpload}
            disabled={featureBarDisabled}
            onFeatureBarClick={
              featureBarDisabled || isFeatureBarReadonly ? noop : onFeatureBarClick
            }
            hideEditEntrance={isFeatureBarReadonly}
          />
        </div>
      )}
    </>
  )
}
const ChatInputAreaWrapper = (props: ChatInputAreaProps) => {
  return (
    <FileContextProvider>
      <ChatInputArea {...props} />
    </FileContextProvider>
  )
}
export default ChatInputAreaWrapper
