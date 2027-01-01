import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { ChatItem, Feedback } from '../../types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { Toggle } from '@langgenius/dify-ui/toggle'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import EditAnnotationDialog from '@/app/components/app/annotation/edit-annotation-modal'
import { AudioBtn } from '@/app/components/base/audio-btn'
import Log from '@/app/components/base/chat/chat/log'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import AnnotationCtrlButton from '@/app/components/base/features/new-feature-panel/annotation-reply/annotation-ctrl-button'
import { useChatConfigContext } from '../context'

type OperationProps = {
  answerActionPosition?: AnswerActionPosition
  item: ChatItem
  question: string
  index: number
  maxSize: number
  contentWidth: number
  hasWorkflowProcess: boolean
  noChatInput?: boolean
}

export type AnswerActionPosition = 'auto' | 'below'

const feedbackTooltipClassName = 'max-w-65'
// On touch-only devices there is no hover, so the action bar must be visible
// without a hover state. On hover-capable devices we keep the desktop pattern
// (hidden until the parent message is hovered or a popup is open inside it).
const answerActiveFlexClassName =
  'flex [@media(hover:hover)]:hidden [@media(hover:hover)]:group-hover:flex [@media(hover:hover)]:group-has-data-popup-open:flex'
const answerActiveBlockClassName =
  'block [@media(hover:hover)]:hidden [@media(hover:hover)]:group-hover:block [@media(hover:hover)]:group-has-data-popup-open:block'
const feedbackActionsClassName =
  'flex pointer-events-none opacity-0 group-hover:pointer-events-auto group-hover:opacity-100 focus-within:pointer-events-auto focus-within:opacity-100 has-data-popup-open:pointer-events-auto has-data-popup-open:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100'
const accentPressedClassName =
  'data-pressed:bg-state-accent-active data-pressed:text-text-accent data-pressed:hover:bg-state-accent-active-alt'
const destructivePressedClassName =
  'data-pressed:bg-state-destructive-hover data-pressed:text-text-destructive data-pressed:hover:bg-state-destructive-hover data-pressed:hover:text-text-destructive'

function joinPublicContent(blocks: Array<string | undefined>) {
  return blocks.filter((block): block is string => !!block?.trim()).join('\n\n')
}

function getPublicResponseContent(item: ChatItem) {
  if (item.content.trim()) return item.content

  const responseContent = joinPublicContent(
    item.agent_response_parts?.map((part) =>
      part.type === 'message' ? part.content : undefined,
    ) ?? [],
  )
  if (responseContent) return responseContent

  return joinPublicContent(item.agent_thoughts?.map((thought) => thought.answer) ?? [])
}

type FeedbackFormProps = {
  isSubmitting: boolean
  onSubmit: (content: string) => void
}

function FeedbackForm({ isSubmitting, onSubmit }: FeedbackFormProps) {
  const { t } = useTranslation(['common'])
  const feedbackTextareaId = useId()
  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        const content = new FormData(event.currentTarget).get('feedback-content')
        onSubmit(typeof content === 'string' ? content : '')
      }}
    >
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['feedback.title'], { ns: 'common' }) || 'Provide Feedback'}
        </DialogTitle>
        <DialogDescription>
          {t(($) => $['feedback.subtitle'], { ns: 'common' }) ||
            'Please tell us what went wrong with this response'}
        </DialogDescription>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          disabled={isSubmitting}
        />
      </DialogHeader>
      <DialogBody>
        <label
          htmlFor={feedbackTextareaId}
          className="mb-2 block system-sm-semibold text-text-secondary"
        >
          {t(($) => $['feedback.content'], { ns: 'common' }) || 'Feedback Content'}
        </label>
        <Textarea
          id={feedbackTextareaId}
          name="feedback-content"
          readOnly={isSubmitting}
          placeholder={
            t(($) => $['feedback.placeholder'], { ns: 'common' }) ||
            'Please describe what went wrong or how we can improve…'
          }
          rows={4}
          className="w-full"
        />
      </DialogBody>
      <DialogFooter>
        <DialogClose disabled={isSubmitting} render={<Button />}>
          {t(($) => $['operation.cancel'], { ns: 'common' }) || 'Cancel'}
        </DialogClose>
        <Button type="submit" variant="primary" loading={isSubmitting}>
          {t(($) => $['operation.submit'], { ns: 'common' }) || 'Submit'}
        </Button>
      </DialogFooter>
    </form>
  )
}

function Operation({
  answerActionPosition = 'auto',
  item,
  question,
  index,
  maxSize,
  contentWidth,
  hasWorkflowProcess,
  noChatInput,
}: OperationProps) {
  const { t } = useTranslation(['appLog', 'common'])
  const {
    config,
    onOpenLog,
    canOpenLog,
    onAnnotationAdded,
    onAnnotationEdited,
    onAnnotationRemoved,
    onFeedback,
    onRegenerate,
    showRegenerate,
    readonly,
  } = useChatConfigContext()
  // Submitting replaces the dialog trigger with the current rating button.
  const feedbackRef = useRef<HTMLButtonElement>(null)
  const feedbackActionsRef = useRef<DialogActions>(null)
  const [isSubmittingFeedback, setIsSubmittingFeedback] = useState(false)
  const { id, isOpeningStatement, annotation, feedback, adminFeedback, humanInputFormDataList } =
    item
  const [userFeedbackOverride, setUserFeedbackOverride] = useState<Feedback>()
  const [adminFeedbackOverride, setAdminFeedbackOverride] = useState<Feedback>()

  const content = getPublicResponseContent(item)
  const hasPublicContent = !!content.trim()
  const availableLogAction = onOpenLog && (canOpenLog?.(item) ?? true) ? onOpenLog : undefined

  const displayUserFeedback = userFeedbackOverride ?? feedback
  const displayAdminFeedback = adminFeedbackOverride ?? adminFeedback

  const hasUserFeedback = !!displayUserFeedback?.rating
  const hasAdminFeedback = !!displayAdminFeedback?.rating

  const shouldShowUserFeedbackBar =
    !isOpeningStatement && config?.supportFeedback && !!onFeedback && !config?.supportAnnotation
  const shouldShowAdminFeedbackBar =
    !isOpeningStatement && config?.supportFeedback && !!onFeedback && !!config?.supportAnnotation
  const canManageAnnotation =
    !readonly && !!onAnnotationAdded && !!onAnnotationEdited && !!onAnnotationRemoved
  const shouldShowAnnotationAction =
    canManageAnnotation &&
    hasPublicContent &&
    !!config?.supportAnnotation &&
    !!config.annotation_reply?.enabled &&
    !humanInputFormDataList?.length

  const userFeedbackLabel =
    t(($) => $['table.header.userRate'], { ns: 'appLog' }) || 'User feedback'
  const adminFeedbackLabel =
    t(($) => $['table.header.adminRate'], { ns: 'appLog' }) || 'Admin feedback'
  const likeLabel = t(($) => $['detail.operation.like'], { ns: 'appLog' }) || 'Like'
  const dislikeLabel = t(($) => $['detail.operation.dislike'], { ns: 'appLog' }) || 'Dislike'
  const regenerateLabel = t(($) => $['operation.regenerate'], { ns: 'common' }) || 'Regenerate'

  const buildFeedbackTooltip = (
    feedbackData?: Feedback | null,
    label: string = userFeedbackLabel,
  ) => {
    if (!feedbackData?.rating) return label

    const ratingLabel =
      feedbackData.rating === 'like'
        ? t(($) => $['detail.operation.like'], { ns: 'appLog' }) || 'like'
        : t(($) => $['detail.operation.dislike'], { ns: 'appLog' }) || 'dislike'
    const feedbackText = feedbackData.content?.trim()

    if (feedbackText) return `${label}: ${ratingLabel} - ${feedbackText}`

    return `${label}: ${ratingLabel}`
  }

  const handleFeedback = async (
    rating: 'like' | 'dislike' | null,
    content?: string,
    target: 'user' | 'admin' = 'user',
  ) => {
    if (!config?.supportFeedback || !onFeedback) return false

    try {
      await onFeedback(id, { rating, content })

      const nextFeedback = rating === null ? { rating: null } : { rating, content }

      if (target === 'admin') setAdminFeedbackOverride(nextFeedback)
      else setUserFeedbackOverride(nextFeedback)
      return true
    } catch {
      return false
    }
  }

  const handleLikeClick = (target: 'user' | 'admin') => {
    void handleFeedback('like', undefined, target)
  }

  const handleFeedbackSubmit = async (content: string) => {
    setIsSubmittingFeedback(true)
    const succeeded = await handleFeedback(
      'dislike',
      content,
      config?.supportAnnotation ? 'admin' : 'user',
    )
    setIsSubmittingFeedback(false)
    if (succeeded) feedbackActionsRef.current?.close()
  }

  const operationWidth = useMemo(() => {
    let width = 0
    if (!isOpeningStatement) width += 26
    if (!isOpeningStatement && availableLogAction) width += 28 + 8
    if (!isOpeningStatement && config?.text_to_speech?.enabled && hasPublicContent) width += 26
    if (!isOpeningStatement && shouldShowAnnotationAction) width += 26
    if (shouldShowUserFeedbackBar) width += hasUserFeedback ? 28 + 8 : 60 + 8
    if (shouldShowAdminFeedbackBar)
      width += (hasAdminFeedback ? 28 : 60) + 8 + (hasUserFeedback ? 28 : 0)

    return width
  }, [
    config?.text_to_speech?.enabled,
    hasAdminFeedback,
    hasPublicContent,
    hasUserFeedback,
    isOpeningStatement,
    availableLogAction,
    shouldShowAdminFeedbackBar,
    shouldShowAnnotationAction,
    shouldShowUserFeedbackBar,
  ])

  const positionRight = useMemo(
    () => answerActionPosition === 'auto' && operationWidth < maxSize,
    [answerActionPosition, operationWidth, maxSize],
  )

  return (
    <>
      <div
        className={cn(
          'absolute flex justify-end gap-1',
          hasWorkflowProcess && 'inset-e-2 -bottom-4',
          !positionRight && 'inset-e-2 -bottom-4',
          !hasWorkflowProcess && positionRight && 'top-2.25!',
        )}
        style={!hasWorkflowProcess && positionRight ? { left: contentWidth + 8 } : {}}
        data-testid="operation-bar"
      >
        <Dialog
          actionsRef={feedbackActionsRef}
          disablePointerDismissal
          onOpenChange={(open, eventDetails) => {
            if (!open && isSubmittingFeedback && eventDetails.reason !== 'imperative-action')
              eventDetails.cancel()
          }}
        >
          {shouldShowUserFeedbackBar && !humanInputFormDataList?.length && (
            <div
              className={cn(
                'ms-1 items-center gap-0.5 rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-md backdrop-blur-xs',
                hasUserFeedback ? 'flex' : feedbackActionsClassName,
              )}
            >
              {hasUserFeedback ? (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <Toggle
                        ref={feedbackRef}
                        className={
                          displayUserFeedback?.rating === 'like'
                            ? accentPressedClassName
                            : destructivePressedClassName
                        }
                        pressed
                        onPressedChange={(pressed) =>
                          !pressed && void handleFeedback(null, undefined, 'user')
                        }
                        render={
                          <IconButton
                            aria-label={`${userFeedbackLabel}: ${displayUserFeedback?.rating === 'like' ? likeLabel : dislikeLabel}`}
                          >
                            {displayUserFeedback?.rating === 'like' ? (
                              <span aria-hidden="true" className="i-ri-thumb-up-line size-4" />
                            ) : (
                              <span aria-hidden="true" className="i-ri-thumb-down-line size-4" />
                            )}
                          </IconButton>
                        }
                      />
                    }
                  />
                  <TooltipContent className={feedbackTooltipClassName}>
                    {buildFeedbackTooltip(displayUserFeedback, userFeedbackLabel)}
                  </TooltipContent>
                </Tooltip>
              ) : (
                <>
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <Toggle
                          className={accentPressedClassName}
                          pressed={false}
                          onPressedChange={(pressed) => pressed && handleLikeClick('user')}
                          render={
                            <IconButton aria-label={`${userFeedbackLabel}: ${likeLabel}`}>
                              <span aria-hidden="true" className="i-ri-thumb-up-line size-4" />
                            </IconButton>
                          }
                        />
                      }
                    />
                    <TooltipContent>{likeLabel}</TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <DialogTrigger
                          ref={feedbackRef}
                          render={
                            <IconButton aria-label={`${userFeedbackLabel}: ${dislikeLabel}`}>
                              <span aria-hidden="true" className="i-ri-thumb-down-line size-4" />
                            </IconButton>
                          }
                        />
                      }
                    />
                    <TooltipContent>{dislikeLabel}</TooltipContent>
                  </Tooltip>
                </>
              )}
            </div>
          )}
          {shouldShowAdminFeedbackBar && !humanInputFormDataList?.length && (
            <div
              className={cn(
                'ms-1 items-center gap-0.5 rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-md backdrop-blur-xs',
                hasAdminFeedback || hasUserFeedback ? 'flex' : feedbackActionsClassName,
              )}
            >
              {displayUserFeedback?.rating && (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <span
                        role="img"
                        aria-label={buildFeedbackTooltip(displayUserFeedback, userFeedbackLabel)}
                        className={cn(
                          'inline-flex size-6 items-center justify-center rounded-lg p-0.5',
                          displayUserFeedback.rating === 'like'
                            ? 'bg-state-accent-active text-text-accent'
                            : 'bg-state-destructive-hover text-text-destructive',
                        )}
                      >
                        <span
                          aria-hidden="true"
                          className={cn(
                            'size-4',
                            displayUserFeedback.rating === 'like'
                              ? 'i-ri-thumb-up-line'
                              : 'i-ri-thumb-down-line',
                          )}
                        />
                      </span>
                    }
                  />
                  <TooltipContent className={feedbackTooltipClassName}>
                    {buildFeedbackTooltip(displayUserFeedback, userFeedbackLabel)}
                  </TooltipContent>
                </Tooltip>
              )}

              {displayUserFeedback?.rating && (
                <div className="mx-1 h-3 w-[0.5px] bg-components-actionbar-border" />
              )}
              {hasAdminFeedback ? (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <Toggle
                        ref={feedbackRef}
                        className={
                          displayAdminFeedback?.rating === 'like'
                            ? accentPressedClassName
                            : destructivePressedClassName
                        }
                        pressed
                        onPressedChange={(pressed) =>
                          !pressed && void handleFeedback(null, undefined, 'admin')
                        }
                        render={
                          <IconButton
                            aria-label={`${adminFeedbackLabel}: ${displayAdminFeedback?.rating === 'like' ? likeLabel : dislikeLabel}`}
                          >
                            {displayAdminFeedback?.rating === 'like' ? (
                              <span aria-hidden="true" className="i-ri-thumb-up-line size-4" />
                            ) : (
                              <span aria-hidden="true" className="i-ri-thumb-down-line size-4" />
                            )}
                          </IconButton>
                        }
                      />
                    }
                  />
                  <TooltipContent className={feedbackTooltipClassName}>
                    {buildFeedbackTooltip(displayAdminFeedback, adminFeedbackLabel)}
                  </TooltipContent>
                </Tooltip>
              ) : (
                <>
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <Toggle
                          className={accentPressedClassName}
                          pressed={false}
                          onPressedChange={(pressed) => pressed && handleLikeClick('admin')}
                          render={
                            <IconButton aria-label={`${adminFeedbackLabel}: ${likeLabel}`}>
                              <span aria-hidden="true" className="i-ri-thumb-up-line size-4" />
                            </IconButton>
                          }
                        />
                      }
                    />
                    <TooltipContent>{`${adminFeedbackLabel}: ${likeLabel}`}</TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger
                      render={
                        <DialogTrigger
                          ref={feedbackRef}
                          render={
                            <IconButton aria-label={`${adminFeedbackLabel}: ${dislikeLabel}`}>
                              <span aria-hidden="true" className="i-ri-thumb-down-line size-4" />
                            </IconButton>
                          }
                        />
                      }
                    />
                    <TooltipContent>{`${adminFeedbackLabel}: ${dislikeLabel}`}</TooltipContent>
                  </Tooltip>
                </>
              )}
            </div>
          )}
          <DialogContent finalFocus={feedbackRef}>
            <FeedbackForm isSubmitting={isSubmittingFeedback} onSubmit={handleFeedbackSubmit} />
          </DialogContent>
        </Dialog>
        {availableLogAction && !isOpeningStatement && (
          <div className={cn('block', answerActiveBlockClassName)}>
            <Log logItem={item} onOpenLog={availableLogAction} />
          </div>
        )}
        {!isOpeningStatement && (
          <div
            className={cn(
              'ms-1 flex items-center gap-0.5 rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-md backdrop-blur-xs',
              answerActiveFlexClassName,
            )}
            data-testid="operation-actions"
          >
            {config?.text_to_speech?.enabled &&
              hasPublicContent &&
              !humanInputFormDataList?.length && (
                <AudioBtn id={id} value={content} voice={config?.text_to_speech?.voice} />
              )}
            {hasPublicContent && !humanInputFormDataList?.length && (
              <CopyFeedback content={content} />
            )}
            {(showRegenerate ?? !noChatInput) && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <IconButton aria-label={regenerateLabel} onClick={() => onRegenerate?.(item)}>
                      <span aria-hidden="true" className="i-ri-reset-left-line size-4" />
                    </IconButton>
                  }
                />
                <TooltipContent>{regenerateLabel}</TooltipContent>
              </Tooltip>
            )}
            {shouldShowAnnotationAction &&
              (annotation?.id ? (
                <EditAnnotationDialog
                  appId={config?.appId || ''}
                  annotationId={annotation.id}
                  question={question}
                  answer={content}
                  createdAt={annotation.created_at}
                  onEdited={(question, answer) => onAnnotationEdited?.(question, answer, index)}
                  onRemoved={() => onAnnotationRemoved?.(index)}
                />
              ) : (
                <AnnotationCtrlButton
                  appId={config?.appId || ''}
                  messageId={id}
                  query={question}
                  answer={content}
                  onAdded={(id, authorName) =>
                    onAnnotationAdded?.(id, authorName, question, content, index)
                  }
                />
              ))}
          </div>
        )}
      </div>
    </>
  )
}

export default memo(Operation)
