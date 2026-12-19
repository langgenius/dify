import type { Session } from './use-session'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useLayoutEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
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
    recorderRef,
  } = session
  const { t } = useTranslation([
    'workflow',
    'workflowGenerator',
    'common',
    'workflowComments',
    'difyBuilder',
  ])
  const dictating = phase === 'starting' || phase === 'speaking'
  const replyLabel = t(($) => $['comments.placeholder.reply'], { ns: 'workflowComments' })
  const failed = t(($) => $['workflowGenerator.applyFailed'], { ns: 'workflowGenerator' })
  const threadRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    const thread = threadRef.current
    if (thread && turns.length) thread.scrollTop = thread.scrollHeight
    const target = dictating || applyError ? cancelRef.current : inputRef.current
    target?.focus({ preventScroll: true })
  }, [turns, dictating, applyError])
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (phase === 'review' && text.trim()) void plan(text, origin, applyError)
      }}
      className={`${styles.composer} absolute flex w-96 flex-col gap-3 overflow-auto rounded-2xl border border-divider-subtle bg-components-panel-bg p-3 text-text-primary shadow-lg`}
    >
      <Field invalid={!!error} className="flex min-h-0 flex-col gap-3">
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
            <FieldLabel>
              {followingUp
                ? replyLabel
                : t(($) => $['workflowGenerator.instruction'], { ns: 'workflowGenerator' })}
            </FieldLabel>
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
        ) : dictating ? (
          <div className="relative min-h-16">
            <Signal inline phase={phase} recorderRef={recorderRef} />
          </div>
        ) : (
          <Textarea
            ref={inputRef}
            className="min-h-16 rounded-lg bg-components-input-bg-normal p-2 system-sm-regular"
            placeholder={followingUp ? replyLabel : undefined}
            onKeyDown={(event) => {
              if (
                followingUp &&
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
            onValueChange={(value) => {
              setText(value)
              setError('')
            }}
          />
        )}
        {error && (
          <FieldError match role="alert">
            {error}
          </FieldError>
        )}
        {!dictating && !applyError && (
          <FieldDescription className="sr-only">
            {t(($) => $['validation.maxLength'], { ns: 'difyBuilder', limit: 3000 })}
          </FieldDescription>
        )}
      </Field>
      <div className="flex flex-wrap items-center justify-end gap-2">
        {phase === 'review' && !followingUp && !applyError && (
          <EffortSelect className="me-auto w-auto text-text-secondary" />
        )}
        {followingUp && !applyError && (voiceEnabled || dictating) && (
          <Button
            type="button"
            size="sm"
            className="me-auto"
            disabled={phase === 'starting' || !!text.trim()}
            onClick={() => {
              if (phase === 'speaking') void finish()
              else if (phase === 'review' && origin) void record(origin)
            }}
          >
            <span
              aria-hidden
              className={
                phase === 'speaking'
                  ? 'i-ri-stop-circle-fill size-4 text-text-destructive'
                  : 'i-ri-mic-line size-4'
              }
            />
            {phase === 'speaking'
              ? t(($) => $['voiceInput.stop'], { ns: 'common' })
              : t(($) => $['voiceInput.start'], { ns: 'common' })}
          </Button>
        )}
        <Button ref={cancelRef} type="button" size="sm" onClick={cancelTask}>
          {applyError
            ? t(($) => $['pointAndTalk.stop'], { ns: 'workflow' })
            : t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        {!dictating && (
          <Button
            size="sm"
            variant={suggestion ? 'secondary' : 'primary'}
            disabled={!text.trim()}
            type="submit"
          >
            {applyError
              ? t(($) => $['pointAndTalk.repair'], { ns: 'workflow' })
              : followingUp
                ? t(($) => $['operation.send'], { ns: 'common' })
                : t(($) => $['workflowGenerator.generate'], { ns: 'workflowGenerator' })}
          </Button>
        )}
      </div>
    </form>
  )
}
