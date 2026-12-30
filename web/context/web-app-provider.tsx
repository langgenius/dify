import type { PropsWithChildren } from 'react'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useLocation, useSearchParams } from 'react-router'
import {
  isWebAppSigninPath,
  resolveWebAppLoginRedirect,
} from '@/app/(webapp)/webapp-signin/login-redirect'
import { getProcessedSystemVariablesFromUrlParams } from '@/app/components/base/chat/utils'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { webAppAccessModeQueryOptions } from '@/service/share-queries'
import { parseWebAppAddress } from '@/service/webapp-address'
import { useWebAppStore } from './web-app-context'

const getShareCodeFromRedirectUrl = (redirectUrl: string | null): string | null => {
  return resolveWebAppLoginRedirect(redirectUrl, window.location.origin)?.address.code || null
}
const getShareCodeFromPathname = (pathname: string): string | null => {
  return parseWebAppAddress(pathname)?.code || null
}

const WebAppStoreProvider = ({ children }: PropsWithChildren) => {
  useSuspenseQuery(systemFeaturesQueryOptions())
  const updateWebAppAccessMode = useWebAppStore((state) => state.updateWebAppAccessMode)
  const updateShareCode = useWebAppStore((state) => state.updateShareCode)
  const updateEmbeddedUserId = useWebAppStore((state) => state.updateEmbeddedUserId)
  const updateEmbeddedConversationId = useWebAppStore((state) => state.updateEmbeddedConversationId)
  const { pathname } = useLocation()
  const [searchParams] = useSearchParams()
  const redirectUrlParam = searchParams.get('redirect_url')
  const searchParamsString = searchParams.toString()

  // Compute shareCode directly
  const redirectShareCode = getShareCodeFromRedirectUrl(redirectUrlParam)
  const shareCode =
    redirectShareCode || (isWebAppSigninPath(pathname) ? null : getShareCodeFromPathname(pathname))
  useEffect(() => {
    updateShareCode(shareCode)
  }, [shareCode, updateShareCode])

  useEffect(() => {
    let cancelled = false
    const syncEmbeddedUserId = async () => {
      try {
        const { user_id, conversation_id } = await getProcessedSystemVariablesFromUrlParams()
        if (!cancelled) {
          updateEmbeddedUserId(user_id || null)
          updateEmbeddedConversationId(conversation_id || null)
        }
      } catch {
        if (!cancelled) {
          updateEmbeddedUserId(null)
          updateEmbeddedConversationId(null)
        }
      }
    }
    void syncEmbeddedUserId()
    return () => {
      cancelled = true
    }
  }, [searchParamsString, updateEmbeddedUserId, updateEmbeddedConversationId])

  const {
    isLoading,
    data: accessModeResult,
    refetch: recheckAccess,
  } = useQuery({
    ...webAppAccessModeQueryOptions(shareCode),
    refetchOnWindowFocus: 'always',
  })

  useEffect(() => {
    if (!shareCode) return
    // Query handles visibility changes. Switching windows can also refocus a still-visible tab.
    const onFocus = () => {
      if (document.visibilityState === 'visible') void recheckAccess({ cancelRefetch: false })
    }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [shareCode, recheckAccess])

  useEffect(() => {
    if (accessModeResult?.accessMode) updateWebAppAccessMode(accessModeResult.accessMode)
  }, [accessModeResult, updateWebAppAccessMode, shareCode])

  if (isLoading) return <LoadingPlaceholder />
  return <>{children}</>
}
export default WebAppStoreProvider
