import type { SsoProtocol } from '@dify/contracts/api/console/system-features/types.gen'
import { zSsoProtocol } from '@dify/contracts/api/console/system-features/zod.gen'
import { Button } from '@langgenius/dify-ui/button'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { resolveWebAppLoginRedirect } from '@/app/(webapp)/webapp-signin/login-redirect'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import {
  fetchMembersOAuth2SSOUrl,
  fetchMembersOIDCSSOUrl,
  fetchMembersSAMLSSOUrl,
} from '@/service/share'
import { getClientLoginFallback } from '@/utils/login-redirect'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { basePath } from '@/utils/var'

type SSOAuthProps = {
  protocol: SsoProtocol
}

function SSOAuth({ protocol }: SSOAuthProps) {
  const navigate = useNavigate()
  const { t } = useTranslation(['login'])
  const [searchParams] = useSearchParams()

  const redirectUrl = searchParams.get('redirect_url')

  const [isLoading, setIsLoading] = useState(false)

  useEffect(() => {
    if (!resolveWebAppLoginRedirect(redirectUrl, window.location.origin))
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
  }, [redirectUrl, navigate])

  const handleSSOLogin = () => {
    const loginRedirect = resolveWebAppLoginRedirect(redirectUrl, window.location.origin)
    if (!loginRedirect) {
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
      return
    }
    setIsLoading(true)
    if (protocol === zSsoProtocol.enum.saml) {
      fetchMembersSAMLSSOUrl(loginRedirect.appCode, loginRedirect.target.href)
        .then((res) => {
          window.location.assign(res.url)
        })
        .catch(reportRequestError)
        .finally(() => {
          setIsLoading(false)
        })
    } else if (protocol === zSsoProtocol.enum.oidc) {
      fetchMembersOIDCSSOUrl(loginRedirect.appCode, loginRedirect.target.href)
        .then((res) => {
          window.location.assign(res.url)
        })
        .catch(reportRequestError)
        .finally(() => {
          setIsLoading(false)
        })
    } else if (protocol === zSsoProtocol.enum.oauth2) {
      fetchMembersOAuth2SSOUrl(loginRedirect.appCode, loginRedirect.target.href)
        .then((res) => {
          window.location.assign(res.url)
        })
        .catch(reportRequestError)
        .finally(() => {
          setIsLoading(false)
        })
    } else {
      toast.error(t(($) => $['error.invalidSSOProtocol'], { ns: 'login' }))
      setIsLoading(false)
    }
  }

  return (
    <Button
      tabIndex={0}
      onClick={() => {
        handleSSOLogin()
      }}
      disabled={isLoading}
      className="w-full"
    >
      <span
        aria-hidden
        className="i-custom-vender-solid-security-lock-01 size-5 text-text-accent-light-mode-only"
      />
      <span className="truncate">{t(($) => $.withSSO, { ns: 'login' })}</span>
    </Button>
  )
}

export default SSOAuth
