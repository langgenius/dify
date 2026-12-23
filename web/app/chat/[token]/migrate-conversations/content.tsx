'use client'

import type { MigrationDataChoice } from '@/app/components/share/signin-confirmation'
import { Button } from '@langgenius/dify-ui/button'
import { queryOptions, useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import AppUnavailable from '@/app/components/base/app-unavailable'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import SignInConfirmation from '@/app/components/share/signin-confirmation'
import { PASSPORT_LOCAL_STORAGE_NAME } from '@/config'
import { useParams, useSearchParams } from '@/next/navigation'
import { getHttpErrorStatus, isUnauthorizedError } from '@/service/http-error'
import { webAppInfoQueryOptions } from '@/service/share-queries'
import { webAppClient, webAppQuery } from '@/service/webapp'
import {
  getAnonymousWebAppPassport,
  getWebAppAuthSessionSnapshot,
  removeAnonymousWebAppPassport,
  subscribeWebAppAuthSession,
  webAppLogout,
} from '@/service/webapp-auth'
import { beginWebAppAccountLogin, resolveWebAppAccountReturn } from '@/service/webapp/login'
import { claimWebAppMigration, loadWebAppMigrationCandidates } from '@/service/webapp/migration'
import { getErrorMessage } from '@/utils/error-message'
import { basePath } from '@/utils/var'

const migrationCandidatesQueryOptions = (authSession: number) =>
  queryOptions({
    queryKey: ['webapp', 'migration', 'candidates', authSession],
    queryFn: ({ signal }) => loadWebAppMigrationCandidates(signal),
    retry: false,
  })

export default function MigrateConversationsContent() {
  const { t } = useTranslation(['common', 'login', 'share'])
  const { token } = useParams<{ token: string }>()
  const searchParams = useSearchParams()
  const fallbackParams = new URLSearchParams(searchParams.toString())
  fallbackParams.delete('redirect_url')
  const currentSearch = fallbackParams.toString()
  const continueHref =
    resolveWebAppAccountReturn(searchParams.get('redirect_url'))?.url ||
    `${basePath}/chat/${encodeURIComponent(token)}${currentSearch ? `?${currentSearch}` : ''}`
  const { data: appInfo, error } = useQuery(webAppInfoQueryOptions())
  const supportsMigration =
    appInfo?.mode === 'workflow' || appInfo?.mode === 'advanced-chat' || appInfo?.mode === 'chat'
  const authSession = useSyncExternalStore(
    subscribeWebAppAuthSession,
    getWebAppAuthSessionSnapshot,
    () => 0,
  )
  const profile = useQuery(
    webAppQuery.account.profile.get.queryOptions({
      context: { authSession },
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const candidates = useQuery({
    ...migrationCandidatesQueryOptions(authSession),
    enabled: supportsMigration,
  })
  const migration = useMutation({
    meta: { errorToast: false },
    mutationFn: async (choice: MigrationDataChoice) => {
      if (choice === 'continue') return
      const selectedCandidates = candidates.data || []
      if (choice === 'delete') {
        if (supportsMigration) {
          for (const candidate of selectedCandidates)
            removeAnonymousWebAppPassport(candidate.credential)
        } else {
          const passport = getAnonymousWebAppPassport({ kind: 'default', code: token })
          if (passport)
            removeAnonymousWebAppPassport({ key: PASSPORT_LOCAL_STORAGE_NAME(token), passport })
        }
        return
      }
      if (supportsMigration) await claimWebAppMigration(selectedCandidates)
    },
    onSuccess: () => window.location.replace(continueHref),
  })
  const accountSignIn = useMutation({
    meta: { errorToast: false },
    mutationFn: async (switchAccount: boolean) => {
      const address = { kind: 'default', code: token } as const
      const parameters = await webAppClient.parameters.get(undefined, {
        context: { address },
      })
      if (!parameters.account_login_enabled)
        throw new Error(t(($) => $['api.actionFailed'], { ns: 'common' }))
      if (switchAccount) await webAppLogout(null)
      const target = await beginWebAppAccountLogin(
        `${parameters.console_web_url}/signin`,
        continueHref,
      )
      const signInUrl = new URL(target)
      if (switchAccount) signInUrl.searchParams.set('switch_account', '1')
      window.location.assign(signInUrl.href)
    },
  })
  useEffect(() => {
    if (
      profile.isSuccess &&
      supportsMigration &&
      candidates.isSuccess &&
      candidates.data.length === 0
    )
      window.location.replace(continueHref)
  }, [profile.isSuccess, supportsMigration, candidates.data, candidates.isSuccess, continueHref])

  if (
    isUnauthorizedError(profile.error) ||
    isUnauthorizedError(candidates.error) ||
    isUnauthorizedError(migration.error)
  ) {
    return (
      <div className="flex flex-col items-center gap-4">
        <h1 className="title-xl-semi-bold text-text-primary">
          {t(($) => $['history.title'], { ns: 'login' })}
        </h1>
        <Button loading={accountSignIn.isPending} onClick={() => accountSignIn.mutate(false)}>
          {t(($) => $['auth.signIn'], { ns: 'share' })}
        </Button>
        {accountSignIn.error && (
          <p role="alert" className="system-sm-regular text-text-destructive">
            {getErrorMessage(accountSignIn.error) ??
              t(($) => $['api.actionFailed'], { ns: 'common' })}
          </p>
        )}
      </div>
    )
  }

  if (accountSignIn.isPending) {
    return <LoadingPlaceholder className="min-h-48" label={t(($) => $.loading, { ns: 'common' })} />
  }

  if (error || profile.isError || (supportsMigration && candidates.isError)) {
    const status = getHttpErrorStatus(error)
    return (
      <AppUnavailable className="size-auto" code={status ?? 500} isUnknownReason={status !== 404} />
    )
  }

  if (
    !appInfo ||
    profile.isPending ||
    (supportsMigration && (candidates.isPending || candidates.data?.length === 0))
  ) {
    return <LoadingPlaceholder className="min-h-48" label={t(($) => $.loading, { ns: 'common' })} />
  }

  return (
    <SignInConfirmation
      key={`${token}:${appInfo.mode}`}
      accountName={profile.data.name}
      supportsMigration={supportsMigration}
      app={appInfo.site}
      continueHref={continueHref}
      isSubmitting={migration.isPending}
      actionError={getErrorMessage(migration.error) ?? getErrorMessage(accountSignIn.error)}
      onSwitchAccount={() => accountSignIn.mutate(true)}
      onConfirm={(choice) => migration.mutate(choice)}
    />
  )
}
