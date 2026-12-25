import type { ApprovalContext } from '@/service/device-flow'
import { Button } from '@langgenius/dify-ui/button'
import { useEffect, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { ConsentHeading } from '@/features/auth-consent/consent-heading'
import { SignedInAccount } from '@/features/auth-consent/signed-in-account'
import { approveExternal, fetchApprovalContext } from '@/service/device-flow'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { approveErrorCopy } from '../utils/error-copy'

type Props = {
  onApproved: () => void
  onError: (message: string) => void
}

/**
 * AuthorizeSSO is the external-SSO branch authorize screen. On mount it
 * fetches /openapi/v1/oauth/device/approval-context to learn subject_email,
 * issuer, user_code, and csrf_token from the device_approval_grant cookie.
 * On Approve click, posts /openapi/v1/oauth/device/approve-external with
 * the CSRF header.
 *
 * The user_code in state is bound to the cookie by server; we do not accept
 * one from the URL because the SSO branch deliberately detaches from the
 * pre-SSO ?user_code=... query param.
 */
const AuthorizeSSO = ({ onApproved, onError }: Props) => {
  const { t } = useTranslation(['deviceFlow'])
  const [ctx, setCtx] = useState<ApprovalContext | null>(null)
  const [busy, setBusy] = useState(false)
  const [loadErr, setLoadErr] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    fetchApprovalContext()
      .then((c) => {
        if (!cancelled) {
          setCtx(c)
          setLoadErr(null)
        }
      })
      .catch((e) => {
        if (!cancelled) setLoadErr(approveErrorCopy(e, t))
      })
    return () => {
      cancelled = true
    }
  }, [t])

  const approve = async () => {
    if (!ctx) return
    setBusy(true)
    await runWithCleanup(
      async () => {
        try {
          await approveExternal(ctx, ctx.user_code)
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

  // loadErr and loading states render without the icon-circle pattern intentionally —
  // they occur before the SSO identity is established, so there is no terminal
  // state to decorate. The device.route.tsx error_* states cover post-lookup failures.
  if (loadErr) {
    return (
      <div className="flex flex-col gap-2">
        <ConsentHeading title={t(($) => $['authorize.sessionInvalidTitle'])} />
        <p className="body-md-regular text-text-secondary">
          <Trans
            i18nKey={($) => $['authorize.sessionInvalidBody']}
            ns="deviceFlow"
            components={{
              codeTag: <code className="rounded bg-components-input-bg-normal px-1 font-mono" />,
            }}
          />
        </p>
      </div>
    )
  }
  if (!ctx) {
    return (
      <div className="body-md-regular text-text-secondary">
        {t(($) => $['authorize.loadingSession'])}
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <ConsentHeading title={t(($) => $['authorize.title'])} />
        <p className="body-md-regular text-text-secondary">
          {t(($) => $['authorize.ssoSubtitle'])}
        </p>
      </div>
      <SignedInAccount name={ctx.subject_email} email={t(($) => $['authorize.viaSSO'])} />
      {ctx.subject_issuer && (
        <div className="rounded-xl bg-background-section-burn-inverted px-3 py-2 system-sm-regular text-text-secondary">
          {t(($) => $['authorize.identityProvider'])}{' '}
          <span className="system-sm-semibold text-text-primary">{ctx.subject_issuer}</span>
        </div>
      )}
      <Button variant="primary" size="lg" className="w-full" onClick={approve} loading={busy}>
        {t(($) => $['authorize.approve'])}
      </Button>
    </div>
  )
}

export default AuthorizeSSO
