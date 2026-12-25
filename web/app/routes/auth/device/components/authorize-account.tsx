import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ConsentActions } from '@/features/auth-consent/consent-actions'
import { ConsentHeading } from '@/features/auth-consent/consent-heading'
import { SignedInAccount } from '@/features/auth-consent/signed-in-account'
import { deviceApproveAccount, deviceDenyAccount } from '@/service/device-flow'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { approveErrorCopy } from '../utils/error-copy'

type Props = {
  userCode: string
  accountEmail?: string
  accountName?: string
  accountAvatarUrl?: string | null
  defaultWorkspace?: string
  onApproved: () => void
  onDenied: () => void
  onError: (message: string) => void
}

/**
 * AuthorizeAccount is the account-branch authorize screen. Called with a
 * live console session already established (user bounced through /signin).
 * Posts to /openapi/v1/oauth/device/{approve,deny}; these endpoints mint
 * the dfoa_ token server-side.
 */
const AuthorizeAccount = ({
  userCode,
  accountEmail,
  accountName,
  accountAvatarUrl,
  defaultWorkspace,
  onApproved,
  onDenied,
  onError,
}: Props) => {
  const { t } = useTranslation(['deviceFlow'])
  const [busy, setBusy] = useState(false)

  const approve = async () => {
    setBusy(true)
    await runWithCleanup(
      async () => {
        try {
          await deviceApproveAccount(userCode)
          onApproved()
        } catch (e) {
          onError(approveErrorCopy(e, t))
        }
      },
      () => {
        setBusy(false)
      },
    )
  }

  const deny = async () => {
    setBusy(true)
    await runWithCleanup(
      async () => {
        try {
          await deviceDenyAccount(userCode)
          onDenied()
        } catch (e) {
          onError(approveErrorCopy(e, t))
        }
      },
      () => {
        setBusy(false)
      },
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <ConsentHeading title={t(($) => $['authorize.title'])} />
        <p className="body-md-regular text-text-secondary">
          {t(($) => $['authorize.accountSubtitle'])}
        </p>
      </div>
      <SignedInAccount
        name={accountName}
        email={accountEmail}
        avatarUrl={accountAvatarUrl}
        workspace={defaultWorkspace}
      />
      <ConsentActions
        allowLabel={t(($) => $['authorize.approve'])}
        onAllow={approve}
        onCancel={deny}
        pending={busy}
      />
    </div>
  )
}

export default AuthorizeAccount
