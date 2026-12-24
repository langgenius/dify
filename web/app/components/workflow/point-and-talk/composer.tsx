import type { Session } from './use-session'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useId, useLayoutEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import TextareaAutosize from 'react-textarea-autosize'
import { isImeComposing } from '@/utils/ime'
import EffortSelect from './effort-select'
import Signal from './signal'
import styles from './signal.module.css'

export default function Composer({
  session,
  voiceEnabled,
  imePending,
}: {
  session: Session
  voiceEnabled: boolean
  imePending: () => boolean
}) {
  const {
    phase,
    origin,
    text,
    setText,
    turns,
    followingUp,
    error,
    setError,
    applyError,
    suggestion,
    confirmRoute,
    cancelTask,
    plan,
    record,
    finish,
    cancelRecording,
    pointerRef,
    recorderRef,
  } = session
  const { t } = useTranslation([
    'workflow',
    'workflowGenerator',
    'common',
    'workflowComments',
    'difyBuilder',
  ])
  const textareaId = useId()
  const descriptionId = useId()
  const errorId = useId()
  const dictating = phase === 'starting' || phase === 'speaking'
  const replyLabel = t(($) => $['comments.placeholder.reply'], { ns: 'workflowComments' })
  const instructionLabel = t(($) => $['workflowGenerator.instruction'], { ns: 'workflowGenerator' })
  const holdToTalkLabel = t(($) => $['pointAndTalk.holdToTalk'], { ns: 'workflow' })
  const sendLabel = followingUp
    ? t(($) => $['operation.send'], { ns: 'common' })
    : t(($) => $['workflowGenerator.generate'], { ns: 'workflowGenerator' })
  const failed = t(($) => $['workflowGenerator.applyFailed'], { ns: 'workflowGenerator' })
  const threadRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const voiceRef = useRef<HTMLButtonElement>(null)
  const holdKeyRef = useRef<string | null>(null)
  useLayoutEffect(() => {
    const thread = threadRef.current
    if (thread && turns.length) thread.scrollTop = thread.scrollHeight
    if (applyError) {
      cancelRef.current?.focus({ preventScroll: true })
      return
    }
    if (!dictating && document.activeElement !== voiceRef.current)
      inputRef.current?.focus({ preventScroll: true })
  }, [turns, dictating, applyError])
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (phase === 'review' && text.trim()) void plan(text, origin, applyError)
      }}
      className={`${styles.composer} absolute flex w-96 flex-col gap-3 overflow-auto rounded-2xl border border-divider-subtle bg-components-panel-bg p-3 text-text-primary shadow-lg`}
    >
      <div className="flex min-h-0 flex-col gap-3">
        <div className="flex items-center gap-2 system-sm-medium">
          <span
            className={`${dictating ? 'i-ri-mic-line' : 'i-ri-sparkling-2-fill'} size-5 text-text-accent`}
            aria-hidden="true"
          />
          {applyError ? (
            failed
          ) : dictating ? (
            t(($) => $[`voiceInput.${phase}`], { ns: 'common' })
          ) : (
            <label htmlFor={textareaId} className="cursor-default">
              {followingUp ? replyLabel : instructionLabel}
            </label>
          )}
          {origin && phase === 'review' && !followingUp && (
            <span className="ms-auto system-xs-regular text-text-tertiary">
              {Math.round(origin.x)}, {Math.round(origin.y)}
            </span>
          )}
        </div>
        {followingUp && (
          <div
            className="flex min-h-20 flex-col gap-3 overflow-y-auto system-sm-regular"
            ref={threadRef}
            aria-live="polite"
          >
            {turns.map(({ id, turn: { instruction, clarification } }) => (
              <div key={id} className="flex flex-col gap-2 wrap-anywhere whitespace-pre-wrap">
                <p className="max-w-[85%] self-end rounded-xl bg-background-default-subtle px-3 py-2 text-text-secondary">
                  {instruction}
                </p>
                <div className="flex gap-2">
                  <span
                    aria-hidden
                    className="mt-0.5 i-ri-sparkling-2-fill size-4 shrink-0 text-text-accent"
                  />
                  <p>{clarification}</p>
                </div>
              </div>
            ))}
          </div>
        )}
        {applyError ? (
          <>
            <p className="max-h-24 overflow-auto system-sm-regular wrap-anywhere whitespace-pre-wrap">
              {text}
            </p>
            <div
              role="alert"
              className="system-sm-regular wrap-anywhere whitespace-pre-wrap text-text-secondary"
            >
              {suggestion?.repair.route ?? applyError}
            </div>
            {suggestion && (
              <Button size="sm" variant="primary" type="button" onClick={confirmRoute}>
                {suggestion.repair.operations.some((op) => op.kind === 'delete')
                  ? `${t(($) => $['operation.delete'], { ns: 'common' })}: ${suggestion.nodes.find((n) => n.id === suggestion.repair.operations[0]?.id)?.data.title}`
                  : t(($) => $['operation.confirm'], { ns: 'common' })}
              </Button>
            )}
          </>
        ) : (
          <div
            className={cn(
              'flex items-end gap-1.5 rounded-xl border border-components-chat-input-border bg-components-panel-bg-blur py-1.5 ps-2.5 pe-1.5 shadow-xs transition-colors focus-within:border-components-input-border-active focus-within:outline-2 focus-within:-outline-offset-1 focus-within:outline-text-accent',
              error &&
                'border-components-input-border-destructive focus-within:border-components-input-border-destructive focus-within:outline-text-destructive',
            )}
          >
            {dictating ? (
              <div className="flex min-h-8 min-w-0 flex-1 items-center">
                <Signal inline phase={phase} recorderRef={recorderRef} />
              </div>
            ) : (
              <TextareaAutosize
                id={textareaId}
                ref={inputRef}
                minRows={1}
                maxRows={5}
                aria-invalid={!!error || undefined}
                aria-describedby={error ? `${descriptionId} ${errorId}` : descriptionId}
                className="max-h-32 min-h-8 w-full min-w-0 flex-1 resize-none self-center bg-transparent py-2 system-sm-regular text-text-primary outline-hidden placeholder:text-components-input-text-placeholder"
                placeholder={
                  followingUp
                    ? replyLabel
                    : t(($) => $['workflowGenerator.instructionPlaceholder'], {
                        ns: 'workflowGenerator',
                      })
                }
                onKeyDown={(event) => {
                  if (
                    event.key === 'Enter' &&
                    !event.shiftKey &&
                    !isImeComposing(event) &&
                    !imePending()
                  ) {
                    event.preventDefault()
                    event.currentTarget.form?.requestSubmit()
                  }
                }}
                maxLength={3000}
                value={text}
                onChange={(event) => {
                  setText(event.target.value)
                  setError('')
                }}
              />
            )}
            <div className="flex shrink-0 items-center gap-1">
              {(voiceEnabled || dictating) && (
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <IconButton
                        ref={voiceRef}
                        type="button"
                        size="lg"
                        variant={dictating ? 'secondary-accent' : 'default'}
                        aria-label={holdToTalkLabel}
                        aria-pressed={dictating}
                        className="shrink-0 touch-none select-none"
                        onContextMenu={(event) => event.preventDefault()}
                        onPointerDown={(event) => {
                          if (
                            phase !== 'review' ||
                            !origin ||
                            event.button !== 0 ||
                            !event.isPrimary ||
                            pointerRef.current !== null
                          )
                            return
                          event.preventDefault()
                          pointerRef.current = event.pointerId
                          event.currentTarget.setPointerCapture(event.pointerId)
                          void record(origin, true)
                        }}
                        onPointerUp={(event) => {
                          if (pointerRef.current === event.pointerId) void finish(origin)
                        }}
                        onPointerCancel={(event) => {
                          if (pointerRef.current === event.pointerId) cancelRecording()
                        }}
                        onLostPointerCapture={(event) => {
                          if (pointerRef.current === event.pointerId) cancelRecording()
                        }}
                        onKeyDown={(event) => {
                          if (
                            (event.key === ' ' || event.key === 'Enter') &&
                            !event.repeat &&
                            phase === 'review' &&
                            origin &&
                            pointerRef.current === null
                          ) {
                            event.preventDefault()
                            holdKeyRef.current = event.key
                            pointerRef.current = -1
                            void record(origin, true)
                          }
                        }}
                        onKeyUp={(event) => {
                          if (holdKeyRef.current === event.key) {
                            event.preventDefault()
                            holdKeyRef.current = null
                            void finish(origin)
                          }
                        }}
                        onBlur={() => {
                          if (holdKeyRef.current !== null) {
                            holdKeyRef.current = null
                            cancelRecording()
                          }
                        }}
                      >
                        <span
                          aria-hidden="true"
                          className={dictating ? 'i-ri-mic-fill size-4' : 'i-ri-mic-line size-4'}
                        />
                      </IconButton>
                    }
                  />
                  <TooltipContent>{holdToTalkLabel}</TooltipContent>
                </Tooltip>
              )}
              <IconButton
                size="lg"
                variant="primary"
                aria-label={sendLabel}
                className="shrink-0"
                disabled={dictating || !text.trim()}
                type="submit"
              >
                <span aria-hidden="true" className="i-ri-send-plane-2-fill size-4" />
              </IconButton>
            </div>
          </div>
        )}
        {error && (
          <p id={errorId} role="alert" className="system-xs-regular text-text-destructive">
            {error}
          </p>
        )}
        {!dictating && !applyError && (
          <span id={descriptionId} className="sr-only">
            {t(($) => $['validation.maxLength'], { ns: 'difyBuilder', limit: 3000 })}
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2">
        {!followingUp && !applyError && (
          <EffortSelect className="me-auto w-auto text-text-secondary" />
        )}
        <Button ref={cancelRef} type="button" size="sm" onClick={cancelTask}>
          {applyError
            ? t(($) => $['pointAndTalk.stop'], { ns: 'workflow' })
            : t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        {applyError && (
          <Button
            size="sm"
            variant={suggestion ? 'secondary' : 'primary'}
            disabled={!text.trim()}
            type="submit"
          >
            {t(($) => $['pointAndTalk.repair'], { ns: 'workflow' })}
          </Button>
        )}
      </div>
    </form>
  )
}
