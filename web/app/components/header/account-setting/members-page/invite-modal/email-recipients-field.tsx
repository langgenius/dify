'use client'

import type { KeyboardEvent } from 'react'
import type { EmailRecipient } from './email-recipients'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { hasEmailDelimiter, mergeEmailRecipients } from './email-recipients'

type EmailRecipientsFieldProps = {
  recipients: EmailRecipient[]
  draft: string
  onRecipientsChange: (recipients: EmailRecipient[]) => void
  onDraftChange: (draft: string) => void
  onChange?: () => void
  disabled?: boolean
}

function isRightToLeft(element: HTMLElement) {
  return getComputedStyle(element).direction === 'rtl' || document.documentElement.dir === 'rtl'
}

export function EmailRecipientsField({
  recipients,
  draft,
  onRecipientsChange,
  onDraftChange,
  onChange,
  disabled = false,
}: EmailRecipientsFieldProps) {
  const { t } = useTranslation(['common', 'workspaceMembers'])
  const internalInputRef = useRef<HTMLInputElement>(null)
  const chipButtonRef = useRef<Array<HTMLButtonElement | null>>([])
  const selectDraftOnRenderRef = useRef(false)
  const [draftTouched, setDraftTouched] = useState(false)
  const hasInvalidRecipient = recipients.some(({ isValid }) => !isValid)
  const draftRecipients = mergeEmailRecipients([], draft)
  const hasInvalidDraft = Boolean(
    draftTouched && draft.trim() && draftRecipients.some(({ isValid }) => !isValid),
  )
  const fieldError =
    hasInvalidRecipient || hasInvalidDraft
      ? t(($) => $['members.emailInvalid'], { ns: 'workspaceMembers' })
      : null

  const validateRecipients = (value: unknown) => {
    const nextDraft = typeof value === 'string' ? value : draft
    const nextRecipients = mergeEmailRecipients(recipients, nextDraft)

    if (nextRecipients.length === 0)
      return t(($) => $['members.emailRequired'], { ns: 'workspaceMembers' })

    if (nextRecipients.some(({ isValid }) => !isValid))
      return t(($) => $['members.emailInvalid'], { ns: 'workspaceMembers' })

    return null
  }

  const updateRecipients = (nextRecipients: EmailRecipient[]) => {
    onRecipientsChange(nextRecipients)
    onChange?.()
  }

  const updateDraft = (nextDraft: string) => {
    onDraftChange(nextDraft)
    onChange?.()
  }

  const focusInput = (select = false) => {
    internalInputRef.current?.focus()
    if (select) {
      selectDraftOnRenderRef.current = true
      internalInputRef.current?.select()
    }
  }

  useEffect(() => {
    if (!selectDraftOnRenderRef.current) return

    internalInputRef.current?.select()
    selectDraftOnRenderRef.current = false
  }, [draft])

  const removeRecipient = (index: number, focus: 'input' | 'neighbor') => {
    const nextRecipients = recipients.filter((_, recipientIndex) => recipientIndex !== index)
    const nextFocusIndex = index < nextRecipients.length ? index : index - 1
    const neighborIndex = index < recipients.length - 1 ? index + 1 : index - 1
    const neighbor = neighborIndex >= 0 ? chipButtonRef.current[neighborIndex] : null

    updateRecipients(nextRecipients)

    if (focus === 'neighbor' && nextFocusIndex >= 0) {
      neighbor?.focus()
      return
    }

    focusInput()
  }

  const editRecipient = (index: number) => {
    const recipient = recipients[index]
    if (!recipient) return

    updateRecipients(recipients.filter((_, recipientIndex) => recipientIndex !== index))
    updateDraft(recipient.value)
    setDraftTouched(false)
    focusInput(true)
  }

  const commitDraft = () => {
    if (!draft.trim()) return

    if (draftRecipients.some(({ isValid }) => !isValid)) {
      setDraftTouched(true)
      return
    }

    updateRecipients(mergeEmailRecipients(recipients, draft))
    updateDraft('')
    setDraftTouched(false)
  }

  const handleChipKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number,
    isValid: boolean,
  ) => {
    if (disabled) return

    if (event.key === 'Backspace' || event.key === 'Delete') {
      event.preventDefault()
      removeRecipient(index, 'neighbor')
      return
    }

    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (isValid) focusInput()
      else editRecipient(index)
      return
    }

    const rtl = isRightToLeft(event.currentTarget)
    const previousKey = rtl ? 'ArrowRight' : 'ArrowLeft'
    const nextKey = rtl ? 'ArrowLeft' : 'ArrowRight'

    if (event.key === previousKey && index > 0) {
      event.preventDefault()
      chipButtonRef.current[index - 1]?.focus()
    } else if (event.key === nextKey) {
      event.preventDefault()
      if (index < recipients.length - 1) chipButtonRef.current[index + 1]?.focus()
      else focusInput()
    }
  }

  return (
    <Field name="emails" invalid={Boolean(fieldError)} validate={validateRecipients}>
      <div className="flex items-center justify-between gap-3">
        <FieldLabel>
          {t(($) => $['members.emailRecipients'], { ns: 'workspaceMembers' })}
        </FieldLabel>
        {recipients.length > 0 && (
          <span aria-live="polite" className="py-1 body-xs-regular text-text-tertiary tabular-nums">
            {t(($) => $['members.recipientCount'], {
              ns: 'workspaceMembers',
              count: recipients.length,
            })}
          </span>
        )}
      </div>
      <InputGroup
        // oxlint-disable-next-line shadcn/no-restyle -- Recipient chips keep the shared field indicator while showing their own navigation highlight.
        className="max-h-24 flex-wrap content-start gap-1 overflow-y-auto px-1 py-0.75 focus-within:outline-2 focus-within:outline-offset-0 focus-within:outline-state-accent-solid focus-within:outline-solid"
      >
        {recipients.length > 0 && (
          <ul
            aria-label={t(($) => $['members.emailRecipients'], { ns: 'workspaceMembers' })}
            className="contents"
          >
            {recipients.map(({ value, isValid }, index) => {
              const errorId = `email-recipient-${encodeURIComponent(value)}-error`

              return (
                <li
                  key={value}
                  className={cn(
                    'flex h-6 max-w-full items-center gap-0.5 rounded-md border border-divider-deep bg-components-badge-white-to-dark ps-1.5 pe-1 system-xs-regular text-text-secondary',
                    '-outline-offset-2 outline-state-accent-solid focus-within:outline-2 focus-within:outline-solid',
                    !isValid &&
                      'border-state-destructive-hover-alt bg-state-destructive-hover text-text-destructive',
                    disabled && 'text-components-input-text-filled-disabled',
                  )}
                >
                  <button
                    ref={(node) => {
                      chipButtonRef.current[index] = node
                    }}
                    type="button"
                    tabIndex={-1}
                    disabled={disabled}
                    aria-label={
                      isValid
                        ? value
                        : `${t(($) => $['operation.edit'], { ns: 'common' })} ${value}`
                    }
                    aria-describedby={!isValid ? errorId : undefined}
                    className="flex min-w-0 items-center gap-1 truncate text-start outline-hidden"
                    onKeyDown={(event) => handleChipKeyDown(event, index, isValid)}
                    onClick={() => {
                      if (isValid) focusInput()
                      else editRecipient(index)
                    }}
                  >
                    {!isValid && (
                      <span
                        aria-hidden="true"
                        className="i-ri-error-warning-fill size-3.5 shrink-0"
                      />
                    )}
                    <span className="truncate">{value}</span>
                  </button>
                  <button
                    type="button"
                    tabIndex={-1}
                    disabled={disabled}
                    aria-label={`${t(($) => $['operation.remove'], { ns: 'common' })} ${value}`}
                    className="flex size-4 shrink-0 items-center justify-center rounded-sm text-text-tertiary enabled:hover:bg-state-base-hover-alt enabled:hover:text-text-secondary disabled:cursor-not-allowed disabled:text-components-input-text-filled-disabled"
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => removeRecipient(index, 'input')}
                  >
                    <span aria-hidden="true" className="i-ri-close-line size-3.5" />
                  </button>
                  {!isValid && (
                    <span id={errorId} className="sr-only">
                      {t(($) => $['members.emailInvalid'], { ns: 'workspaceMembers' })}
                    </span>
                  )}
                </li>
              )
            })}
          </ul>
        )}
        <InputGroupInput
          ref={internalInputRef}
          type="text"
          disabled={disabled}
          autoComplete="off"
          spellCheck={false}
          inputMode="email"
          placeholder={
            recipients.length === 0
              ? t(($) => $['members.emailPlaceholder'], { ns: 'workspaceMembers' })
              : ''
          }
          value={draft}
          // oxlint-disable-next-line shadcn/no-restyle -- The draft input wraps inline after the recipient chips, so it sizes to a chip row.
          className={cn('h-6 py-0', recipients.length > 0 ? 'min-w-12 px-1' : 'min-w-40 px-2')}
          onChange={(event) => {
            updateDraft(event.target.value)
            setDraftTouched(false)
          }}
          onBlur={() => setDraftTouched(true)}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing) {
              if (event.key === 'Enter') event.preventDefault()
              return
            }

            if (event.key === 'Enter' && draft.trim()) {
              event.preventDefault()
              commitDraft()
              return
            }

            if (event.key === 'Backspace' && !draft && recipients.length > 0) {
              event.preventDefault()
              updateRecipients(recipients.slice(0, -1))
              return
            }

            const rtl = isRightToLeft(event.currentTarget)
            const chipNavigationKey = rtl ? 'ArrowRight' : 'ArrowLeft'
            if (event.key === chipNavigationKey && !draft && recipients.length > 0) {
              event.preventDefault()
              chipButtonRef.current[recipients.length - 1]?.focus()
            }
          }}
          onPaste={(event) => {
            const pastedText = event.clipboardData.getData('text')
            if (!hasEmailDelimiter(pastedText)) return

            event.preventDefault()
            const input = event.currentTarget
            const selectionStart = input.selectionStart ?? input.value.length
            const selectionEnd = input.selectionEnd ?? selectionStart
            const nextValue = `${input.value.slice(0, selectionStart)}${pastedText}${input.value.slice(selectionEnd)}`
            updateRecipients(mergeEmailRecipients(recipients, nextValue))
            updateDraft('')
            setDraftTouched(false)
          }}
        />
      </InputGroup>
      {fieldError ? (
        <FieldError match>{fieldError}</FieldError>
      ) : (
        <>
          <FieldError />
          <FieldDescription className="group-data-invalid/field:hidden">
            {t(($) => $['members.emailRecipientsTip'], { ns: 'workspaceMembers' })}
          </FieldDescription>
        </>
      )}
    </Field>
  )
}
