import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { ReactNode } from 'react'
import type { CredentialDialogPayload } from './handle'
import { Button } from '@langgenius/dify-ui/button'
import { DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { useIsMutating } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { TextLink } from '@/app/components/base/text-link'
import { getModelLanguage } from '@/i18n/metadata'
import { credentialSubmissionFilter } from './submission'

type CredentialFooterProps = Pick<ButtonProps, 'form' | 'onClick' | 'disabled'> & {
  payload: CredentialDialogPayload
  /** Actions placed before Cancel. */
  children?: ReactNode
}

/** Help link, Cancel and the submit button. The button submits `form`, or runs `onClick`. */
export function CredentialFooter({
  payload,
  form,
  onClick,
  disabled,
  children,
}: CredentialFooterProps) {
  const { t } = useTranslation(['common'])
  const isSubmitting = useIsMutating(credentialSubmissionFilter) > 0
  const language = getModelLanguage(useLocale())
  const { help } = payload.provider

  return (
    <DialogFooter>
      {help && (help.title || help.url) && (
        <TextLink
          href={help.url?.[language] || help.url?.en_US}
          target="_blank"
          className="me-auto inline-block align-middle system-xs-regular"
          onClick={(event) => !help.url && event.preventDefault()}
        >
          {help.title?.[language] || help.url?.[language] || help.title?.en_US || help.url?.en_US}
        </TextLink>
      )}
      {children}
      <DialogClose render={<Button disabled={isSubmitting} />}>
        {t(($) => $['operation.cancel'], { ns: 'common' })}
      </DialogClose>
      <Button
        variant="primary"
        type={form ? 'submit' : 'button'}
        form={form}
        disabled={isSubmitting || disabled}
        onClick={onClick}
      >
        {payload.type === 'new-model' || payload.type === 'known-model'
          ? t(($) => $['operation.add'], { ns: 'common' })
          : t(($) => $['operation.save'], { ns: 'common' })}
      </Button>
    </DialogFooter>
  )
}
