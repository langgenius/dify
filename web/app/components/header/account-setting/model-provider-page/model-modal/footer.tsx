import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { ReactNode } from 'react'
import type { CredentialDialogPayload } from './handle'
import { Button } from '@langgenius/dify-ui/button'
import { DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { TextLink } from '@/app/components/base/text-link'
import { getModelLanguage } from '@/i18n/metadata'
import { ModelModalModeEnum } from '../declarations'
import { useIsCredentialSubmitting } from './submission'

type CredentialFooterProps = Pick<ButtonProps, 'type' | 'form' | 'onClick' | 'disabled'> &
  Pick<CredentialDialogPayload, 'provider' | 'mode'> & {
    /** Actions placed before Cancel. */
    children?: ReactNode
  }

/** Help link, Cancel and the submit button, which takes the remaining button props. */
export function CredentialFooter({
  provider: { help },
  mode,
  disabled,
  children,
  ...submitProps
}: CredentialFooterProps) {
  const { t } = useTranslation(['common'])
  const isSubmitting = useIsCredentialSubmitting()
  const language = getModelLanguage(useLocale())
  const isAdding =
    mode === ModelModalModeEnum.configCustomModel ||
    mode === ModelModalModeEnum.addCustomModelToModelList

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
      <Button variant="primary" disabled={isSubmitting || disabled} {...submitProps}>
        {isAdding
          ? t(($) => $['operation.add'], { ns: 'common' })
          : t(($) => $['operation.save'], { ns: 'common' })}
      </Button>
    </DialogFooter>
  )
}
