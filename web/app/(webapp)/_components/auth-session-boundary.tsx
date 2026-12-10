'use client'

import type { PropsWithChildren } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, useSyncExternalStore } from 'react'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useWebAppStore } from '@/context/web-app-context'
import { usePathname, useSearchParams } from '@/next/navigation'
import { getWebAppAuthSessionSnapshot, subscribeWebAppAuthSession } from '@/service/webapp-auth'
import { isWebAppAccountCallback } from '@/service/webapp/login'
import { isWebAppQueryKey } from '@/service/webapp/webapp-query'
import AccountLoginCallback from './account-login-callback'

const getServerSession = () => 0

const isWebAppSessionQueryKey = (queryKey: readonly unknown[]) =>
  isWebAppQueryKey(queryKey) ||
  (queryKey[0] === 'access-control' &&
    queryKey[1] === 'user-can-access-app' &&
    queryKey[4] === false)

function SessionContent({ children, needsReset }: PropsWithChildren<{ needsReset: boolean }>) {
  const queryClient = useQueryClient()
  const [ready, setReady] = useState(!needsReset)

  useEffect(() => {
    if (!needsReset) return
    let cancelled = false
    const filters = {
      predicate: (query: { queryKey: readonly unknown[] }) =>
        isWebAppSessionQueryKey(query.queryKey),
    }
    // Stop observers from an earlier account before a new App session can mount.
    void queryClient.cancelQueries(filters).then(() => {
      if (cancelled) return
      queryClient.removeQueries(filters)
      useWebAppStore.setState({
        appInfo: null,
        appParams: null,
        appMeta: null,
      })
      setReady(true)
    })
    return () => {
      cancelled = true
    }
  }, [needsReset, queryClient])

  return ready ? children : <LoadingPlaceholder />
}

export default function AuthSessionBoundary({ children }: PropsWithChildren) {
  const pathname = usePathname()
  const params = useSearchParams()
  const session = useSyncExternalStore(
    subscribeWebAppAuthSession,
    getWebAppAuthSessionSnapshot,
    getServerSession,
  )
  const [initialSession] = useState(session)

  return isWebAppAccountCallback(pathname, params) ? (
    <AccountLoginCallback
      key={`${pathname}:${params.get('redirect_url')}:${params.get('login_code')}`}
    />
  ) : (
    <SessionContent key={session} needsReset={session !== initialSession}>
      {children}
    </SessionContent>
  )
}
