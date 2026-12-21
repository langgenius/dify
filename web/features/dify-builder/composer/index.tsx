import type { FileUpload } from '@/app/components/base/features/types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useAtom, useAtomValue, useSetAtom } from 'jotai'
import { useId, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import TextareaAutosize from 'react-textarea-autosize'
import FileUploaderInChatInput from '@/app/components/base/file-uploader/file-uploader-in-chat-input'
import { FileList } from '@/app/components/base/file-uploader/file-uploader-in-chat-input/file-list'
import { useFile } from '@/app/components/base/file-uploader/hooks'
import { useFileStore, useStore as useUploadFiles } from '@/app/components/base/file-uploader/store'
import { TransferMethod } from '@/types/app'
import { useDifyBuilderLocale } from '../i18n/use-builder-locale'
import DifyBuilderModelSelector from '../model/selector'
import { DifyBuilderModelStatus } from '../model/status'
import { useDifyBuilderModel } from '../model/use-model'
import { isModelStatusErrorCode } from '../session/errors'
import {
  difyBuilderMaterialControlAtom,
  difyBuilderRetryableMessageAtom,
  difyBuilderSessionErrorCodeAtom,
  difyBuilderSessionViewAtom,
  difyBuilderTaskControlAtom,
} from '../session/state'
import {
  difyBuilderCanAddMaterialAtom,
  difyBuilderCanComposeAtom,
  difyBuilderCanControlTaskAtom,
  difyBuilderCanRetryFailedMessageAtom,
  difyBuilderCanSendDraftAtom,
  difyBuilderCanvasReadyAtom,
  difyBuilderControlTaskAtom,
  difyBuilderDraftAtom,
  difyBuilderInteractionBusyAtom,
  difyBuilderRetryFailedMessageAtom,
  difyBuilderRunActiveAtom,
  difyBuilderRuntimeAtom,
  difyBuilderSendDraftAtom,
  difyBuilderTaskControlOperationAtom,
} from '../state'
import { DifyBuilderAttachmentScope } from './attachment-scope'

const COMPOSITION_END_DELAY = 50

type ComposerProps = {
  attachmentsOnly?: boolean
  hideStop?: boolean
}

const DifyBuilderPromptInput = ({
  descriptionId,
  conversationCleared,
}: {
  descriptionId?: string
  conversationCleared?: boolean
}) => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['difyBuilder'], { lng: locale })
  const [draft, setDraft] = useAtom(difyBuilderDraftAtom)
  const canCompose = useAtomValue(difyBuilderCanComposeAtom)
  const interactionBusy = useAtomValue(difyBuilderInteractionBusyAtom)
  const isComposingRef = useRef(false)
  const compositionEndTimeout = useTimeout()
  const placeholder = canCompose
    ? t(($) => $.messagePlaceholder, { ns: 'difyBuilder' })
    : interactionBusy && !conversationCleared
      ? t(($) => $.workingPlaceholder, { ns: 'difyBuilder' })
      : t(($) => $.inputUnavailable, { ns: 'difyBuilder' })

  return (
    <TextareaAutosize
      value={draft}
      minRows={2}
      maxRows={8}
      disabled={!canCompose}
      aria-label={t(($) => $.messagePlaceholder, { ns: 'difyBuilder' })}
      aria-describedby={descriptionId}
      placeholder={placeholder}
      className="block w-full resize-none overflow-y-auto overscroll-contain bg-transparent px-2 py-1 text-sm leading-5 tracking-[-0.07px] text-text-primary caret-[#295EFF] outline-hidden placeholder:text-text-placeholder disabled:cursor-not-allowed"
      onChange={(event) => setDraft(event.currentTarget.value)}
      onCompositionStart={() => {
        compositionEndTimeout.clear()
        isComposingRef.current = true
      }}
      onCompositionEnd={() => {
        compositionEndTimeout.start(COMPOSITION_END_DELAY, () => {
          isComposingRef.current = false
        })
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Enter' || event.shiftKey || !draft.trim()) return
        if (event.nativeEvent.isComposing || isComposingRef.current) return
        event.preventDefault()
        event.currentTarget.form?.requestSubmit()
      }}
    />
  )
}

const DifyBuilderComposerAction = ({
  hasModel,
  descriptionId,
  filesReady,
  hasFiles,
  attachmentsOnly,
  hideStop,
}: {
  hasModel: boolean
  descriptionId?: string
  filesReady: boolean
  hasFiles: boolean
  attachmentsOnly: boolean
  hideStop: boolean
}) => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['difyBuilder'], { lng: locale })
  const canSendDraft = useAtomValue(difyBuilderCanSendDraftAtom)
  const canAddMaterial = useAtomValue(difyBuilderCanAddMaterialAtom)
  const canSend =
    hasModel && filesReady && (hasFiles ? canAddMaterial : !attachmentsOnly && canSendDraft)
  const canControl = useAtomValue(difyBuilderCanControlTaskAtom)
  const taskControlOperation = useAtomValue(difyBuilderTaskControlOperationAtom)
  const operation = hideStop && taskControlOperation === 'stop' ? null : taskControlOperation
  const control = useAtomValue(difyBuilderTaskControlAtom)
  const controlTask = useSetAtom(difyBuilderControlTaskAtom)
  const pending = operation !== null && control !== null && control.phase !== 'unknown'
  const label =
    operation === 'stop'
      ? t(($) => $['taskControl.stop'])
      : operation === 'resume'
        ? t(($) => $['taskControl.resume'])
        : t(($) => $.messageSend)
  const icon = pending
    ? 'i-ri-loader-2-line animate-spin motion-reduce:animate-none'
    : operation === 'stop'
      ? 'i-ri-stop-fill'
      : operation === 'resume'
        ? 'i-ri-play-fill'
        : 'i-ri-send-plane-2-fill'

  return (
    <div className="flex items-center gap-1">
      {operation && hasFiles && (
        <IconButton
          type="submit"
          size="lg"
          variant="primary"
          disabled={!canSend}
          aria-label={t(($) => $.messageSend)}
          aria-describedby={descriptionId}
        >
          <span aria-hidden className="i-ri-send-plane-2-fill size-4" />
        </IconButton>
      )}
      <Tooltip>
        <TooltipTrigger
          render={
            <IconButton
              type={operation ? 'button' : 'submit'}
              size="lg"
              variant="primary"
              disabled={operation ? !canControl : !canSend}
              focusableWhenDisabled={pending}
              aria-label={label}
              aria-describedby={descriptionId}
              onClick={
                operation
                  ? (event) => {
                      // A fast Resume can turn this same button into Stop before
                      // the second click of a double-click reaches it.
                      if (event.detail > 1) return
                      void controlTask()
                    }
                  : undefined
              }
            >
              <span aria-hidden className={`${icon} size-4`} />
            </IconButton>
          }
        />
        <TooltipContent>{label}</TooltipContent>
      </Tooltip>
    </div>
  )
}

const DraftFileList = ({
  files,
  fileConfig,
  editable,
}: {
  files: FileEntity[]
  fileConfig: FileUpload
  editable: boolean
}) => {
  const { handleRemoveFile, handleReUploadFile } = useFile(fileConfig)
  const canAddMaterial = useAtomValue(difyBuilderCanAddMaterialAtom)
  return (
    <FileList
      files={files}
      onRemove={handleRemoveFile}
      onReUpload={canAddMaterial ? handleReUploadFile : undefined}
      showDeleteAction={editable}
      showDownloadAction={false}
      canPreview={false}
    />
  )
}

const DifyBuilderComposerContent = ({
  attachmentsOnly = false,
  hideStop = false,
}: ComposerProps) => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['difyBuilder'], { lng: locale })
  const sendDraft = useSetAtom(difyBuilderSendDraftAtom)
  const filesStore = useFileStore()
  const uploadFiles = useUploadFiles((state) => state.files)
  const view = useAtomValue(difyBuilderSessionViewAtom)
  const files = view?.conversation_cleared ? [] : uploadFiles
  const canAddMaterial = useAtomValue(difyBuilderCanAddMaterialAtom)
  const showAttachments = !attachmentsOnly || canAddMaterial || files.length > 0
  const showAction = !attachmentsOnly || files.length > 0
  const material = useAtomValue(difyBuilderMaterialControlAtom)
  const runtime = useAtomValue(difyBuilderRuntimeAtom)
  const fileUploadConfig = runtime?.fileUploadConfig
  const fileConfig = useMemo<FileUpload>(
    () => ({
      enabled: true,
      allowed_file_types: ['custom'],
      allowed_file_extensions: ['.txt', '.md', '.markdown', '.csv', '.pdf', '.xlsx'],
      allowed_file_upload_methods: [TransferMethod.local_file],
      number_limits: 5,
      ...(fileUploadConfig
        ? {
            fileUploadConfig: {
              ...fileUploadConfig,
              file_size_limit: Math.min(10, fileUploadConfig.file_size_limit),
            },
          }
        : {}),
    }),
    [fileUploadConfig],
  )
  const filesReady =
    files.length <= 5 &&
    files.every(
      (file) =>
        file.transferMethod === TransferMethod.local_file &&
        Boolean(file.uploadedId) &&
        file.progress === 100,
    )
  const modelState = useDifyBuilderModel()
  const { model } = modelState
  const hasModel = model !== null
  const errorCode = useAtomValue(difyBuilderSessionErrorCodeAtom)
  const retryableMessage = useAtomValue(difyBuilderRetryableMessageAtom)
  const canRetryFailedMessage = useAtomValue(difyBuilderCanRetryFailedMessageAtom)
  const retryFailedMessage = useSetAtom(difyBuilderRetryFailedMessageAtom)
  const canSendDraft = useAtomValue(difyBuilderCanSendDraftAtom)
  const interactionBusy = useAtomValue(difyBuilderInteractionBusyAtom)
  const statusId = useId()
  const hasModelStatusError = isModelStatusErrorCode(errorCode)
  const showStatus = (showAttachments && !hasModel) || hasModelStatusError
  let onRetryPrompt: (() => Promise<unknown>) | undefined
  if (errorCode === 'model_invocation_failed') {
    if (retryableMessage?.sessionId === view?.session_id) {
      if (canRetryFailedMessage) onRetryPrompt = () => retryFailedMessage()
    } else if (canSendDraft && model) {
      onRetryPrompt = () => sendDraft(model)
    }
  }
  const control = useAtomValue(difyBuilderTaskControlAtom)
  const operation = useAtomValue(difyBuilderTaskControlOperationAtom)
  const runActive = useAtomValue(difyBuilderRunActiveAtom)
  const canvasReady = useAtomValue(difyBuilderCanvasReadyAtom)
  const controlStatusId = useId()
  const attachmentStatusId = useId()
  const attachmentStatus = files.length
    ? view?.task_status === 'abandoned'
      ? t(($) => $['attachments.abandoned'])
      : view?.run_status === 'paused'
        ? t(($) => $['attachments.paused'])
        : null
    : null
  let controlStatus: string | null = null
  if (control?.phase === 'unknown') {
    controlStatus = t(($) => $['taskControl.unknown'])
  } else if (control?.phase === 'saving') {
    controlStatus = t(($) => $['taskControl.saving'])
  } else if (control) {
    controlStatus =
      control.operation === 'stop'
        ? t(($) => $['taskControl.stopping'])
        : t(($) => $['taskControl.resuming'])
  } else if (operation === 'stop' && runActive) {
    controlStatus = t(($) => $['taskControl.running'])
  } else if (operation === 'resume') {
    controlStatus = canvasReady
      ? t(($) => $['taskControl.paused'])
      : t(($) => $['taskControl.syncing'])
  }
  const descriptionId =
    [
      showStatus && statusId,
      controlStatus && controlStatusId,
      attachmentStatus && attachmentStatusId,
    ]
      .filter(Boolean)
      .join(' ') || undefined

  if (!showAttachments && !showAction && !showStatus) return null

  return (
    <>
      {showStatus && (
        <DifyBuilderModelStatus
          {...modelState}
          id={statusId}
          errorCode={errorCode}
          onRetryPrompt={onRetryPrompt}
          retryPromptBusy={interactionBusy}
        />
      )}
      {controlStatus && (
        <p id={controlStatusId} aria-live="polite" className="sr-only">
          {controlStatus}
        </p>
      )}
      {attachmentStatus && (
        <p
          id={attachmentStatusId}
          role="status"
          className="mx-4 mb-2 system-xs-regular text-text-secondary"
        >
          {attachmentStatus}
        </p>
      )}
      {(showAttachments || showAction) && (
        <form
          aria-label={t(($) => $.messagePlaceholder, { ns: 'difyBuilder' })}
          className={cn(
            'mx-4',
            showAttachments &&
              'overflow-hidden rounded-xl border border-components-chat-input-border bg-components-panel-bg-blur shadow-lg backdrop-blur-[5px] focus-within:border-components-input-border-active-prompt-1',
            attachmentsOnly && 'mt-2',
          )}
          onSubmit={(event) => {
            event.preventDefault()
            if (!model || !filesReady) return
            const acceptedFiles = filesStore.getState().files
            if (
              acceptedFiles.length > 5 ||
              acceptedFiles.some(
                (file) =>
                  file.progress !== 100 ||
                  file.transferMethod !== TransferMethod.local_file ||
                  !file.uploadedId,
              )
            )
              return
            const attachments = acceptedFiles.flatMap((file) =>
              file.uploadedId ? [{ upload_file_id: file.uploadedId }] : [],
            )
            void (
              attachments.length
                ? sendDraft(model, { attachments, ...(attachmentsOnly ? { text: '' } : {}) })
                : sendDraft(model)
            ).then((accepted) => {
              if (accepted && filesStore.getState().files === acceptedFiles)
                filesStore.getState().setFiles([])
            })
          }}
        >
          <div className={cn('flex flex-col items-end justify-end', showAttachments && 'p-1.5')}>
            {!!files.length && (
              <div className="max-h-36 w-full overflow-y-auto p-1">
                <DraftFileList files={files} fileConfig={fileConfig} editable={!material} />
              </div>
            )}
            {!attachmentsOnly && (
              <DifyBuilderPromptInput
                descriptionId={descriptionId}
                conversationCleared={view?.conversation_cleared}
              />
            )}
            <div className="flex h-8 w-full shrink-0 items-center justify-between gap-2 ps-1">
              <div className="flex min-w-0 items-center">
                {!attachmentsOnly && <DifyBuilderModelSelector {...modelState} />}
              </div>
              <div className="flex items-center gap-3">
                {showAttachments && (
                  <FileUploaderInChatInput
                    fileConfig={fileConfig}
                    readonly={!canAddMaterial || !runtime?.fileUploadConfig}
                  />
                )}
                {showAction && (
                  <DifyBuilderComposerAction
                    hasModel={hasModel}
                    filesReady={filesReady}
                    hasFiles={files.length > 0}
                    attachmentsOnly={attachmentsOnly}
                    hideStop={hideStop}
                    descriptionId={descriptionId}
                  />
                )}
              </div>
            </div>
          </div>
        </form>
      )}
    </>
  )
}

const DifyBuilderComposer = (props: ComposerProps) => (
  <DifyBuilderAttachmentScope>
    <DifyBuilderComposerContent {...props} />
  </DifyBuilderAttachmentScope>
)
export default DifyBuilderComposer
