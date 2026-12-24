import { useSuspenseQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { toast } from '@/app/notifications'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getEndUserLoginContext, isEndUserSignIn } from './_utils/end-user-login'
import NormalForm from './normal-form'
import OneMoreStep from './one-more-step'
import SwitchAccount from './switch-account'

const SignInPage = () => {
  const [searchParams, setSearchParams] = useSearchParams()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { t } = useTranslation(['accountSettings'])

  const isAccountDeleted = searchParams.get('account_deleted') === 'true'
  const accountDeletedShownRef = useRef(false)

  useEffect(() => {
    if (!isAccountDeleted || accountDeletedShownRef.current) return

    accountDeletedShownRef.current = true
    setSearchParams(
      (current) => {
        current.delete('account_deleted')
        return current
      },
      { replace: true, preventScrollReset: true },
    )
    toast.info(t(($) => $['account.deleteSuccessTip'], { ns: 'accountSettings' }))
  }, [isAccountDeleted, setSearchParams, t])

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
  return <NormalForm />
}

export default SignInPage
