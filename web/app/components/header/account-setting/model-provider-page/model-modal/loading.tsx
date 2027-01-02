import type { CredentialDialogPayload } from './handle'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'
import { AuthFormSkeleton } from '@/app/components/base/form/form-scenarios/auth/skeleton'
import { CredentialFooter } from './footer'
import { useCredentialFields } from './use-credential-fields'

export function CredentialSelectorSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })}>
      <Skeleton className="h-8 rounded-lg" />
    </div>
  )
}

/** Stands in for the credential form while its code loads. */
export function CredentialFormLoading({ payload }: { payload: CredentialDialogPayload }) {
  const fields = useCredentialFields(payload)

  return (
    <>
      <DialogBody>
        {payload.type === 'known-model' ? (
          <CredentialSelectorSkeleton />
        ) : (
          <AuthFormSkeleton {...fields} />
        )}
      </DialogBody>
      <CredentialFooter payload={payload} disabled />
    </>
  )
}
