import { zLicenseStatus } from '@dify/contracts/api/console/system-features/zod.gen'
import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import Cookies from 'js-cookie'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { clearOAuthRegistrationGAGuard } from '@/app/components/base/amplitude/registration-session-state'
import { flushEndUserRegistrationBeforeHandoff } from '@/app/components/base/amplitude/registration-tracking'
import AppUnavailable from '@/app/components/base/app-unavailable'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { TextLink } from '@/app/components/base/text-link'
import {
  OAUTH_NEW_USER_PARAM,
  removeOAuthNewUserParam,
  reportOAuthRegistrationIfNewUser,
} from '@/app/components/oauth-registration-attribution'
import { toast } from '@/app/notifications'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import Link from '@/next/link'
import { useRouter, useSearchParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { isUnauthorizedError } from '@/service/http-error'
import { startWebAppAccountSession } from '@/service/webapp-auth'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { basePath } from '@/utils/var'
import MailAndCodeAuth from './_components/mail-and-code-auth'
import MailAndPasswordAuth from './_components/mail-and-password-auth'
import SocialAuth from './_components/social-auth'
import SSOAuth from './_components/sso-auth'
import {
  getEndUserAccountRedirectUrl,
  getEndUserLoginContext,
  isEndUserSignIn,
} from './_utils/end-user-login'
import { resolvePostLoginRedirect } from './_utils/post-login-redirect'
import Split from './split'

type AuthType = 'code' | 'password'

type EndUserHandoff = {
  href: string
  registrationDelivery?: Promise<void>
  redirected: boolean
}

function NormalForm() {
  const { t } = useTranslation(['login'])
  const router = useRouter()
  const searchParams = useSearchParams()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const isEndUser = isEndUserSignIn(searchParams)
  const accountInput = getEndUserLoginContext(searchParams, systemFeatures.webapp_url)
  // A portal probe can issue a new login code from the still-active Console session.
  // Wait for an explicit login after logout or a failed OAuth return.
  const promptLogin =
    accountInput?.code_challenge &&
    !accountInput.app_code &&
    (searchParams.get('prompt') === 'login' || searchParams.has('message'))
  const probeInput = promptLogin ? null : accountInput
  const sessionQuery = useQuery(
    consoleQuery.login.get.queryOptions({
      input: probeInput ? { query: probeInput } : skipToken,
      meta: { errorToast: false },
      staleTime: 0,
      gcTime: 0,
      retry: false,
      refetchOnWindowFocus: false,
    }),
  )
  const accountSession = probeInput ? sessionQuery : null
  const queryString = searchParams.toString()
  const signupHref = queryString ? `/signup?${queryString}` : '/signup'
  const message = decodeURIComponent(searchParams.get('message') || '')
  const inviteToken = decodeURIComponent(searchParams.get('invite_token') || '')
  const isInviteLink = !isEndUser && Boolean(inviteToken && inviteToken !== 'null')
  // Login probe: 401 stays as `error` (legitimate "not logged in" state on /signin),
  // other errors throw to error.tsx. jumpTo same-pathname guard in service/base.ts
  // prevents the redirect loop on 401.
  const { data: userResp, error: probeError } = useQuery({
    ...userProfileQueryOptions(),
    enabled: !isEndUser && !isInviteLink,
    throwOnError: (err) => !isUnauthorizedError(err),
    refetchOnWindowFocus: false,
  })
  const isLoggedIn = !isInviteLink && !!userResp && !probeError
  const accountCallback = getEndUserAccountRedirectUrl(
    accountSession?.data?.redirect_url,
    probeInput,
    systemFeatures.webapp_url,
    accountSession?.data?.login_code,
  )
  const endUserHandoffRef = useRef<EndUserHandoff | null>(null)
  const isNonCloudEdition =
    systemFeatures.deployment_edition === 'COMMUNITY' ||
    systemFeatures.deployment_edition === 'ENTERPRISE'
  const [selectedAuthType, setSelectedAuthType] = useState<AuthType | null>(null)
  const [email, setEmail] = useState(() => decodeURIComponent(searchParams.get('email') || ''))

  const {
    data: invitationCheckResp,
    isPending: isInviteCheckLoading,
    isError: isInviteCheckError,
  } = useQuery(
    consoleQuery.activate.check.get.queryOptions({
      input: { query: { token: inviteToken } },
      enabled: isInviteLink,
      retry: false,
      refetchOnWindowFocus: false,
    }),
  )

  const workspaceName = invitationCheckResp?.data?.workspace_name || ''
  const isInvitationForCurrentAccount = Boolean(
    invitationCheckResp?.is_valid && invitationCheckResp.data?.is_current_account,
  )
  const hasSocialLogin = systemFeatures.enable_social_oauth_login
  const ssoProtocol = systemFeatures.sso_enforced_for_signin_protocol
  const hasSsoLogin = !isEndUser && systemFeatures.sso_enforced_for_signin && ssoProtocol !== null
  const hasEmailCodeLogin = systemFeatures.enable_email_code_login
  const hasEmailPasswordLogin = systemFeatures.enable_email_password_login
  const hasEmailLogin = hasEmailCodeLogin || hasEmailPasswordLogin
  const defaultAuthType: AuthType = hasEmailPasswordLogin ? 'password' : 'code'
  const authType =
    selectedAuthType === 'password' && hasEmailPasswordLogin
      ? 'password'
      : selectedAuthType === 'code' && hasEmailCodeLogin
        ? 'code'
        : defaultAuthType
  const showORLine = (hasSocialLogin || hasSsoLogin) && hasEmailLogin
  const noLoginMethodsConfigured =
    !hasSocialLogin && !hasEmailCodeLogin && !hasEmailPasswordLogin && !hasSsoLogin
  const allMethodsAreDisabled = noLoginMethodsConfigured || isInviteCheckError
  const shouldRedirectLoggedInUser = isEndUser
    ? Boolean(accountSession?.data?.logged_in && accountCallback)
    : isInviteLink
      ? isInvitationForCurrentAccount
      : isLoggedIn
  const isLoading =
    shouldRedirectLoggedInUser ||
    accountSession?.isPending ||
    (isInviteLink && isInviteCheckLoading)

  useEffect(() => {
    if (isEndUser) {
      if (!accountSession?.data?.logged_in || !accountCallback) return

      const oauthStatus = searchParams.get(OAUTH_NEW_USER_PARAM)
      if (endUserHandoffRef.current?.href !== accountCallback) {
        const persisted = reportOAuthRegistrationIfNewUser(searchParams, 'end_user')
        endUserHandoffRef.current = {
          href: accountCallback,
          registrationDelivery: persisted ? flushEndUserRegistrationBeforeHandoff() : undefined,
          redirected: false,
        }
      }
      const handoff = endUserHandoffRef.current
      if (handoff.redirected) return

      let active = true
      const redirect = () => {
        if (!active) return
        handoff.redirected = true
        if (oauthStatus !== null) {
          if (oauthStatus === 'true') Cookies.remove('utm_info')
          else clearOAuthRegistrationGAGuard()
          removeOAuthNewUserParam()
        }
        if (!accountInput?.app_code && !accountInput?.code_challenge) startWebAppAccountSession()
        replaceLoginRedirect({ kind: 'absolute', href: accountCallback }, router.replace, basePath)
      }

      if (!handoff.registrationDelivery) {
        redirect()
        return
      }
      void handoff.registrationDelivery.then(redirect)
      return () => {
        active = false
      }
    }
    if (isInviteLink) {
      if (!isInvitationForCurrentAccount) return
      router.replace(`/signin/invite-settings?${searchParams.toString()}`)
      return
    }
    if (!isLoggedIn) return

    replaceLoginRedirect(resolvePostLoginRedirect(searchParams), router.replace, basePath)
  }, [
    accountSession?.data,
    accountCallback,
    accountInput?.app_code,
    accountInput?.code_challenge,
    isEndUser,
    isInvitationForCurrentAccount,
    isInviteLink,
    isLoggedIn,
    router,
    searchParams,
  ])

  useEffect(() => {
    if (message) toast.error(message)
  }, [message])

  if (
    isEndUser &&
    (!accountInput ||
      accountSession?.isError ||
      (accountSession?.data?.logged_in && !accountCallback))
  )
    return <AppUnavailable isUnknownReason />

  if (isLoading) {
    return <LoadingPlaceholder />
  }
  if (systemFeatures.license?.status === zLicenseStatus.enum.lost) {
    return (
      <div className="mx-auto mt-8 w-full">
        <div className="relative">
          <div className="rounded-lg bg-linear-to-r from-workflow-workflow-progress-bg-1 to-workflow-workflow-progress-bg-2 p-4">
            <div className="relative mb-2 flex size-10 items-center justify-center rounded-xl bg-components-card-bg shadow">
              <span aria-hidden="true" className="i-ri-contract-line size-5" />
              <span
                aria-hidden="true"
                className="absolute -inset-e-1 -top-1 i-ri-error-warning-fill size-4 text-text-warning-secondary"
              />
            </div>
            <p className="system-sm-medium text-text-primary">
              {t(($) => $.licenseLost, { ns: 'login' })}
            </p>
            <p className="mt-1 system-xs-regular text-text-tertiary">
              {t(($) => $.licenseLostTip, { ns: 'login' })}
            </p>
          </div>
        </div>
      </div>
    )
  }
  if (systemFeatures.license?.status === zLicenseStatus.enum.expired) {
    return (
      <div className="mx-auto mt-8 w-full">
        <div className="relative">
          <div className="rounded-lg bg-linear-to-r from-workflow-workflow-progress-bg-1 to-workflow-workflow-progress-bg-2 p-4">
            <div className="relative mb-2 flex size-10 items-center justify-center rounded-xl bg-components-card-bg shadow">
              <span aria-hidden="true" className="i-ri-contract-line size-5" />
              <span
                aria-hidden="true"
                className="absolute -inset-e-1 -top-1 i-ri-error-warning-fill size-4 text-text-warning-secondary"
              />
            </div>
            <p className="system-sm-medium text-text-primary">
              {t(($) => $.licenseExpired, { ns: 'login' })}
            </p>
            <p className="mt-1 system-xs-regular text-text-tertiary">
              {t(($) => $.licenseExpiredTip, { ns: 'login' })}
            </p>
          </div>
        </div>
      </div>
    )
  }
  if (systemFeatures.license?.status === zLicenseStatus.enum.inactive) {
    return (
      <div className="mx-auto mt-8 w-full">
        <div className="relative">
          <div className="rounded-lg bg-linear-to-r from-workflow-workflow-progress-bg-1 to-workflow-workflow-progress-bg-2 p-4">
            <div className="relative mb-2 flex size-10 items-center justify-center rounded-xl bg-components-card-bg shadow">
              <span aria-hidden="true" className="i-ri-contract-line size-5" />
              <span
                aria-hidden="true"
                className="absolute -inset-e-1 -top-1 i-ri-error-warning-fill size-4 text-text-warning-secondary"
              />
            </div>
            <p className="system-sm-medium text-text-primary">
              {t(($) => $.licenseInactive, { ns: 'login' })}
            </p>
            <p className="mt-1 system-xs-regular text-text-tertiary">
              {t(($) => $.licenseInactiveTip, { ns: 'login' })}
            </p>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto mt-8 w-full">
      {isInviteLink ? (
        <div className="mx-auto w-full">
          <h1 className="title-4xl-semi-bold text-text-primary">
            {t(($) => $.join, { ns: 'login' })}
            {workspaceName}
          </h1>
          {!systemFeatures.branding.enabled && (
            <p className="mt-2 body-md-regular text-text-tertiary">
              {t(($) => $.joinTipStart, { ns: 'login' })}
              {workspaceName}
              {t(($) => $.joinTipEnd, { ns: 'login' })}
            </p>
          )}
        </div>
      ) : (
        <div className="mx-auto w-full">
          <h1 className="title-4xl-semi-bold text-text-primary">
            {systemFeatures.branding.enabled
              ? t(($) => $.pageTitleForE, { ns: 'login' })
              : t(($) => $.pageTitle, { ns: 'login' })}
          </h1>
          <p className="mt-2 body-md-regular text-text-tertiary">
            {t(($) => $.welcome, { ns: 'login' })}
          </p>
        </div>
      )}
      <div className="relative">
        <div className="mt-6 flex flex-col gap-3">
          {hasSocialLogin && <SocialAuth />}
          {hasSsoLogin && (
            <div className="w-full">
              <SSOAuth protocol={ssoProtocol} />
            </div>
          )}
        </div>

        {showORLine && (
          <div className="relative mt-6">
            <div className="flex items-center">
              <div className="h-px flex-1 bg-linear-to-r from-background-gradient-mask-transparent to-divider-regular"></div>
              <span className="px-3 system-xs-medium-uppercase text-text-tertiary">
                {t(($) => $.or, { ns: 'login' })}
              </span>
              <div className="h-px flex-1 bg-linear-to-l from-background-gradient-mask-transparent to-divider-regular"></div>
            </div>
          </div>
        )}
        {hasEmailLogin && (
          <>
            {authType === 'code' ? (
              <MailAndCodeAuth email={email} onEmailChange={setEmail} isInvite={isInviteLink} />
            ) : (
              <MailAndPasswordAuth
                email={email}
                onEmailChange={setEmail}
                isInvite={isInviteLink}
                isEmailSetup={systemFeatures.is_email_setup}
              />
            )}
            {hasEmailCodeLogin && hasEmailPasswordLogin && (
              <button
                type="button"
                className="w-full py-1 text-center"
                onClick={() => {
                  setSelectedAuthType(authType === 'code' ? 'password' : 'code')
                }}
              >
                <span className="system-xs-medium text-components-button-secondary-accent-text">
                  {authType === 'code'
                    ? t(($) => $.usePassword, { ns: 'login' })
                    : t(($) => $.useVerificationCode, { ns: 'login' })}
                </span>
              </button>
            )}
            <Split className="mt-4 mb-5" />
          </>
        )}

        {!isEndUser && systemFeatures.is_allow_register && authType === 'password' && (
          <div className="mb-3 text-[13px] leading-4 font-medium text-text-secondary">
            <span>{t(($) => $['signup.noAccount'], { ns: 'login' })}</span>
            <TextLink render={<Link href={signupHref} />}>
              {t(($) => $['signup.signUp'], { ns: 'login' })}
            </TextLink>
          </div>
        )}
        {allMethodsAreDisabled && (
          <>
            <div className="rounded-lg bg-linear-to-r from-workflow-workflow-progress-bg-1 to-workflow-workflow-progress-bg-2 p-4">
              <div className="mb-2 flex size-10 items-center justify-center rounded-xl bg-components-card-bg shadow">
                <span aria-hidden="true" className="i-ri-door-lock-line size-5" />
              </div>
              <p className="system-sm-medium text-text-primary">
                {t(($) => $.noLoginMethod, { ns: 'login' })}
              </p>
              <p className="mt-1 system-xs-regular text-text-tertiary">
                {t(($) => $.noLoginMethodTip, { ns: 'login' })}
              </p>
            </div>
            <div className="relative my-2 py-2">
              <div className="absolute inset-0 flex items-center" aria-hidden="true">
                <div className="h-px w-full bg-linear-to-r from-background-gradient-mask-transparent via-divider-regular to-background-gradient-mask-transparent"></div>
              </div>
            </div>
          </>
        )}
        {!systemFeatures.branding.enabled && (
          <>
            <div className="mt-2 block w-full system-xs-regular text-text-tertiary">
              {t(($) => $.tosDesc, { ns: 'login' })}
              &nbsp;
              <Link
                className="system-xs-medium text-text-secondary hover:underline"
                target="_blank"
                rel="noopener noreferrer"
                href="https://dify.ai/terms"
              >
                {t(($) => $.tos, { ns: 'login' })}
              </Link>
              &nbsp;&&nbsp;
              <Link
                className="system-xs-medium text-text-secondary hover:underline"
                target="_blank"
                rel="noopener noreferrer"
                href="https://dify.ai/privacy"
              >
                {t(($) => $.pp, { ns: 'login' })}
              </Link>
            </div>
            {isNonCloudEdition && (
              <div className="mt-2 block w-full system-xs-regular text-text-tertiary">
                {t(($) => $.goToInit, { ns: 'login' })}
                &nbsp;
                <Link
                  className="system-xs-medium text-text-secondary hover:underline"
                  href="/install"
                >
                  {t(($) => $.setAdminAccount, { ns: 'login' })}
                </Link>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

export default NormalForm
