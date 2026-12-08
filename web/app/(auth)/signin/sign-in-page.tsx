'use client'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { OAuthRegistrationAnalytics } from '@/app/components/oauth-registration-analytics'
import { toast } from '@/app/notifications'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useSearchParams } from '@/next/navigation'
import { getEndUserLoginContext, isEndUserSignIn } from './_utils/end-user-login'
import NormalForm from './normal-form'
import OneMoreStep from './one-more-step'
import SwitchAccount from './switch-account'

const SignInPage = () => {
  const searchParams = useSearchParams()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { t } = useTranslation(['accountSettings'])

  useEffect(() => {
    const url = new URL(window.location.href)
    if (url.searchParams.get('account_deleted') !== 'true') return

    url.searchParams.delete('account_deleted')
    window.history.replaceState(window.history.state, '', url)
    toast.info(t(($) => $['account.deleteSuccessTip'], { ns: 'accountSettings' }))
  }, [t])

  if (
    searchParams.get('switch_account') === '1' &&
    getEndUserLoginContext(searchParams, systemFeatures.webapp_url)
  ) {
    // End the Console session on its own origin before the login probe can reuse it.
    const params = new URLSearchParams(searchParams.toString())
    params.delete('switch_account')
    return <SwitchAccount redirectTo={`/signin?${params.toString()}`} />
  }

  if (!isEndUserSignIn(searchParams) && searchParams.get('step') === 'next') return <OneMoreStep />
  return (
    <>
      {isEndUserSignIn(searchParams) && <OAuthRegistrationAnalytics entryMode="end_user" />}
      <NormalForm />
    </>
  )
}

export default SignInPage
