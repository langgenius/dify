'use client'

import type { AllowlistRow } from './allowlist-row'
import type { IpEntryErrorCode } from '@/features/network-access/ip-policy'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import {
  IP_POLICY_CIDR_MAX_COUNT,
  isSameIpAddress,
  validateIpEntry,
} from '@/features/network-access/ip-policy'
import { createAllowlistRow } from './allowlist-row'

type AllowlistFieldProps = {
  entries: AllowlistRow[]
  currentIp?: string
  currentIpStatus?: 'loading' | 'error'
  currentIpErrorMessage?: string
  isRetryingCurrentIp?: boolean
  onRetryCurrentIp?: () => void
  onEntriesChange: (entries: AllowlistRow[]) => void
}

export function AllowlistField({
  entries,
  currentIp,
  currentIpStatus,
  currentIpErrorMessage,
  isRetryingCurrentIp = false,
  onRetryCurrentIp,
  onEntriesChange,
}: AllowlistFieldProps) {
  const { t } = useTranslation(['common'])
  const entryInputsRef = useRef(new Map<string, HTMLInputElement>())
  const currentIpActionLabelId = useId()
  const currentIpActionDisabled =
    !!currentIp &&
    (entries.some((entry) => isSameIpAddress(entry.value, currentIp)) ||
      (entries.length >= IP_POLICY_CIDR_MAX_COUNT &&
        entries.every((entry) => entry.value.trim() !== '')))

  const errorMessage = (code: IpEntryErrorCode, max?: 32 | 128) => {
    switch (code) {
      case 'multipleSlashes':
        return t(($) => $['settings.ipPolicyEntryMultipleSlashes'], { ns: 'common' })
      case 'leadingZeros':
        return t(($) => $['settings.ipPolicyEntryLeadingZeros'], { ns: 'common' })
      case 'octetRange':
        return t(($) => $['settings.ipPolicyEntryOctetRange'], { ns: 'common' })
      case 'prefixNotNumber':
        return t(($) => $['settings.ipPolicyEntryPrefixNotNumber'], { ns: 'common' })
      case 'prefixRange':
        return t(($) => $['settings.ipPolicyEntryPrefixRange'], { ns: 'common', max: max ?? 32 })
      case 'invalidIpv6':
        return t(($) => $['settings.ipPolicyEntryInvalidIpv6'], { ns: 'common' })
      default:
        return t(($) => $['settings.ipPolicyEntryUnsupported'], { ns: 'common' })
    }
  }

  const updateEntry = (id: string, value: string) => {
    onEntriesChange(entries.map((entry) => (entry.id === id ? { ...entry, value } : entry)))
  }

  const removeEntry = (id: string) => {
    const index = entries.findIndex((entry) => entry.id === id)
    const nextEntry = entries[index + 1] ?? entries[index - 1] ?? entries[index]
    if (nextEntry) entryInputsRef.current.get(nextEntry.id)?.focus()
    if (entries.length === 1) {
      const row = entries[0]
      if (!row) return
      onEntriesChange([{ ...row, value: '' }])
      return
    }
    onEntriesChange(entries.filter((entry) => entry.id !== id))
  }

  const addCurrentIp = () => {
    if (!currentIp) return
    if (entries.some((entry) => isSameIpAddress(entry.value, currentIp))) return
    const emptyRow = entries.find((entry) => entry.value.trim() === '')
    if (emptyRow) {
      updateEntry(emptyRow.id, currentIp)
      return
    }
    if (entries.length < IP_POLICY_CIDR_MAX_COUNT)
      onEntriesChange([...entries, createAllowlistRow(currentIp)])
  }

  return (
    <Field className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex shrink-0 flex-col gap-1">
        <FieldLabel>{t(($) => $['settings.ipPolicyAllowlist'], { ns: 'common' })}</FieldLabel>
        <FieldDescription>
          {t(($) => $['settings.ipPolicyAllowlistHelp'], { ns: 'common' })}
        </FieldDescription>
      </div>

      <div className="-m-0.5 flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto p-0.5">
        {entries.map((entry) => {
          const result = validateIpEntry(entry.value)
          const invalid = result.kind === 'invalid'

          return (
            <Field key={entry.id} invalid={invalid} className="flex flex-col gap-1.5">
              <div className="flex items-center gap-2">
                <InputGroup className="min-w-0 flex-1">
                  <InputGroupInput
                    ref={(input) => {
                      if (input) entryInputsRef.current.set(entry.id, input)
                      else entryInputsRef.current.delete(entry.id)
                    }}
                    value={entry.value}
                    placeholder="10.0.0.0/8"
                    aria-label={t(($) => $['settings.ipPolicyAllowlist'], { ns: 'common' })}
                    onChange={(event) => updateEntry(entry.id, event.currentTarget.value)}
                  />
                  {invalid && (
                    <InputGroupAddon align="inline-end">
                      <span
                        aria-hidden
                        className="i-ri-error-warning-line size-4 text-text-destructive"
                      />
                    </InputGroupAddon>
                  )}
                </InputGroup>
                <IconButton
                  type="button"
                  size="lg"
                  aria-label={t(($) => $['settings.ipPolicyRemoveEntry'], { ns: 'common' })}
                  onClick={() => removeEntry(entry.id)}
                >
                  <span aria-hidden className="i-ri-delete-bin-line size-4" />
                </IconButton>
              </div>
              {invalid && (
                <FieldError match className="text-text-destructive-secondary">
                  {errorMessage(result.code, result.max)}
                </FieldError>
              )}
            </Field>
          )
        })}
      </div>

      <Button
        type="button"
        variant="secondary"
        size="sm"
        className="shrink-0 self-start"
        disabled={entries.length >= IP_POLICY_CIDR_MAX_COUNT}
        onClick={() => onEntriesChange([...entries, createAllowlistRow()])}
      >
        <span aria-hidden className="i-ri-add-line size-4" />
        {t(($) => $['settings.ipPolicyAddEntry'], { ns: 'common' })}
      </Button>

      {(currentIpStatus || currentIp) && (
        <p className="flex min-h-6 shrink-0 flex-wrap items-center gap-1.5 system-xs-regular text-text-tertiary">
          <span role="status">
            {currentIpStatus === 'loading'
              ? t(($) => $['settings.ipPolicyCurrentIpLoading'], { ns: 'common' })
              : currentIpStatus === 'error'
                ? (currentIpErrorMessage ??
                  t(($) => $['settings.ipPolicyCurrentIpError'], { ns: 'common' }))
                : currentIp &&
                  t(($) => $['settings.ipPolicyCurrentIp'], { ns: 'common', ip: currentIp })}
          </span>
          {(currentIp ||
            ((currentIpStatus === 'error' || isRetryingCurrentIp) && onRetryCurrentIp)) && (
            <Button
              type="button"
              variant={currentIp ? 'ghost-accent' : 'ghost'}
              size="sm"
              aria-labelledby={currentIpActionLabelId}
              loading={isRetryingCurrentIp}
              disabled={currentIpActionDisabled}
              focusableWhenDisabled
              tabIndex={currentIpActionDisabled ? -1 : 0}
              onClick={currentIp ? addCurrentIp : onRetryCurrentIp}
            >
              <span id={currentIpActionLabelId}>
                {currentIp
                  ? t(($) => $['settings.ipPolicyAddCurrentIp'], { ns: 'common' })
                  : t(($) => $['operation.retry'], { ns: 'common' })}
              </span>
            </Button>
          )}
        </p>
      )}
    </Field>
  )
}
