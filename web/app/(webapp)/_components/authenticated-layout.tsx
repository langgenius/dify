import type { ReactNode } from 'react'
import type { WebAppAddress } from '@/service/webapp-address'
import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { memo, useCallback, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate, useSearchParams } from 'react-router'
import AppUnavailable from '@/app/components/base/app-unavailable'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getWebAppEntryState, WebAppEntryContext } from '@/app/components/share/webapp-entry'
import WebAppSignInHandoff from '@/app/components/share/webapp-sign-in-handoff'
import { reportRequestError } from '@/app/query-error-toast'
import { useWebAppStore } from '@/context/web-app-context'
import { useRememberWebAppLanguage } from '@/features/app-access-error/locale'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import {
  webAppAccountStatusQueryOptions,
  webAppInfoQueryOptions,
  webAppMetaQueryOptions,
  webAppParamsQueryOptions,
} from '@/service/share-queries'
import { useWebAppAuthSession } from '@/service/use-webapp-auth-session'
import { webAppQuery } from '@/service/webapp'
import { getWebAppScopeKey, resolveWebAppAddress } from '@/service/webapp-address'
import { expireWebAppAccountSession, getWebAppLoginMode, webAppLogout } from '@/service/webapp-auth'
import { getErrorMessage } from '@/utils/error-message'

const AuthenticatedApp = ({
  address,
  children,
}: {
  address: WebAppAddress
  children: ReactNode
}) => {
  const { t } = useTranslation(['common'])
  const updateAppInfo = useWebAppStore((s) => s.updateAppInfo)
  const updateAppParams = useWebAppStore((s) => s.updateAppParams)
  const updateWebAppMeta = useWebAppStore((s) => s.updateWebAppMeta)
  const authSession = useWebAppAuthSession()
  const {
    isLoading: isLoadingAppParams,
    data: appParams,
    error: appParamsError,
  } = useQuery(webAppParamsQueryOptions(address, authSession))
  const { data: loginStatus, error: loginStatusError } = useQuery(
    webAppAccountStatusQueryOptions(address, authSession),
  )
  useEffect(() => {
    if (loginStatus?.logged_in === false && getWebAppLoginMode() === 'end_user')
      expireWebAppAccountSession()
  }, [loginStatus])
  const {
    isLoading: isLoadingAppInfo,
    data: appInfo,
    error: appInfoError,
  } = useQuery(webAppInfoQueryOptions())
  const {
    isLoading: isLoadingAppMeta,
    data: appMeta,
    error: appMetaError,
  } = useQuery(webAppMetaQueryOptions())
  const { data: webAppAuthEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (systemFeatures) => systemFeatures.webapp_auth.enabled,
  })
  const { data: userCanAccessApp, error: accessCheckError } = useQuery(
    webAppQuery.webapp.permission.get.queryOptions({
      input: webAppAuthEnabled && appInfo ? { query: { appId: appInfo.app_id } } : skipToken,
      context: { address, authSession },
    }),
  )
  const canAccessApp = webAppAuthEnabled ? userCanAccessApp?.result : true
  const entry = getWebAppEntryState({
    app: appInfo,
    parameters: appParams,
    loginStatus,
    loginStatusError: Boolean(loginStatusError),
    canAccess: canAccessApp,
    appDataReady: Boolean(
      appInfo &&
      appParams &&
      appMeta &&
      !isLoadingAppInfo &&
      !isLoadingAppParams &&
      !isLoadingAppMeta,
    ),
    hasError: Boolean(appInfoError || appParamsError || appMetaError || accessCheckError),
  })

  useEffect(() => {
    if (appInfo) updateAppInfo(appInfo)
    if (appParams) updateAppParams(appParams)
    if (appMeta) updateWebAppMeta(appMeta)
  }, [appInfo, appMeta, appParams, updateAppInfo, updateAppParams, updateWebAppMeta])

  useRememberWebAppLanguage(address, canAccessApp ? appInfo?.site.default_language : undefined)

  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [searchParams] = useSearchParams()
  const getSigninUrl = useCallback(() => {
    const params = new URLSearchParams(searchParams)
    params.delete('message')
    const query = params.toString()
    const fullPath = query ? `${pathname}?${query}` : pathname
    params.set('redirect_url', fullPath)
    return `/webapp-signin?${params.toString()}`
  }, [searchParams, pathname])

  const backToHome = useCallback(async () => {
    try {
      await webAppLogout(resolveWebAppAddress())
    } catch (error) {
      reportRequestError(error)
      return
    }
    const url = getSigninUrl()
    void navigate(url, { replace: true })
  }, [getSigninUrl, navigate])

  if (appInfoError) {
    return (
      <div className="flex h-full items-center justify-center">
        <AppUnavailable unknownReason={getErrorMessage(appInfoError)} />
      </div>
    )
  }
  if (appParamsError) {
    return (
      <div className="flex h-full items-center justify-center">
        <AppUnavailable unknownReason={getErrorMessage(appParamsError)} />
      </div>
    )
  }
  if (appMetaError) {
    return (
      <div className="flex h-full items-center justify-center">
        <AppUnavailable unknownReason={getErrorMessage(appMetaError)} />
      </div>
    )
  }
  if (accessCheckError) {
    return (
      <div className="flex h-full items-center justify-center">
        <AppUnavailable unknownReason={getErrorMessage(accessCheckError)} />
      </div>
    )
  }
  if (userCanAccessApp && !userCanAccessApp.result) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-y-2">
        <AppUnavailable className="size-auto" code={403} unknownReason="no permission." />
        <button
          type="button"
          className="appearance-none system-sm-regular text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={backToHome}
        >
          {t(($) => $['userProfile.logout'], { ns: 'common' })}
        </button>
      </div>
    )
  }
  if (entry.status === 'loading') return <LoadingPlaceholder />
  return (
    <WebAppEntryContext value={entry}>
      <WebAppSignInHandoff>{children}</WebAppSignInHandoff>
    </WebAppEntryContext>
  )
}

const AuthenticatedLayout = ({ children }: { children: ReactNode }) => {
  const address = resolveWebAppAddress()
  if (!address) return <LoadingPlaceholder />

  return (
    <AuthenticatedApp key={getWebAppScopeKey(address)} address={address}>
      {children}
    </AuthenticatedApp>
  )
}

export default memo(AuthenticatedLayout)
