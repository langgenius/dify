import { zSsoProtocol } from '@dify/contracts/api/console/system-features/zod.gen'
import { useSuspenseQuery } from '@tanstack/react-query'
import { memo, useCallback, useEffect } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { resolveWebAppLoginRedirect } from '@/app/(webapp)/webapp-signin/login-redirect'
import AppUnavailable from '@/app/components/base/app-unavailable'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { fetchWebOAuth2SSOUrl, fetchWebOIDCSSOUrl, fetchWebSAMLSSOUrl } from '@/service/share'
import { getClientLoginFallback } from '@/utils/login-redirect'
import { replaceLoginRedirect } from '@/utils/login-redirect.client'
import { basePath } from '@/utils/var'

const ExternalMemberSSOAuth = () => {
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()

  const redirectUrl = searchParams.get('redirect_url')
  const protocol = systemFeatures.webapp_auth.sso_config.protocol

  const handleSSOLogin = useCallback(async () => {
    if (protocol === null) return

    const loginRedirect = resolveWebAppLoginRedirect(redirectUrl, window.location.origin)
    if (!loginRedirect) {
      replaceLoginRedirect(getClientLoginFallback(), navigate, basePath)
      return
    }

    try {
      switch (protocol) {
        case zSsoProtocol.enum.saml: {
          const samlRes = await fetchWebSAMLSSOUrl(loginRedirect.appCode, loginRedirect.target.href)
          window.location.assign(samlRes.url)
          break
        }
        case zSsoProtocol.enum.oidc: {
          const oidcRes = await fetchWebOIDCSSOUrl(loginRedirect.appCode, loginRedirect.target.href)
          window.location.assign(oidcRes.url)
          break
        }
        case zSsoProtocol.enum.oauth2: {
          const oauth2Res = await fetchWebOAuth2SSOUrl(
            loginRedirect.appCode,
            loginRedirect.target.href,
          )
          window.location.assign(oauth2Res.url)
          break
        }
        default:
          toast.error('SSO protocol is not supported.')
      }
    } catch (error) {
      reportRequestError(error)
    }
  }, [protocol, redirectUrl, navigate])

  useEffect(() => {
    handleSSOLogin()
  }, [handleSSOLogin])

  if (protocol === null) {
    return (
      <div className="flex h-full items-center justify-center">
        <AppUnavailable code={403} unknownReason="sso protocol is invalid." />
      </div>
    )
  }

  return <LoadingPlaceholder />
}

export default memo(ExternalMemberSSOAuth)
