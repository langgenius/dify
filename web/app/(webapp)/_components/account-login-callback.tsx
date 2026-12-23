'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useMutation } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { useSearchParams } from '@/next/navigation'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import {
  cancelWebAppAccountLogin,
  completeWebAppAccountLogin,
  resolveWebAppAccountReturn,
} from '@/service/webapp/login'
import { getWebAppMigrationTarget } from '@/service/webapp/migration'
import { basePath } from '@/utils/var'

export default function AccountLoginCallback() {
  const { t } = useTranslation(['common', 'share'])
  const params = useSearchParams()
  const redirect = params.get('redirect_url')
  const code = params.get('login_code')
  const { mutate, isError, error } = useMutation({
    meta: { errorToast: false },
    mutationFn: () => completeWebAppAccountLogin(redirect, code || ''),
    onSuccess: (target) => window.location.replace(getWebAppMigrationTarget(target)),
  })
  const message = useRequestErrorMessage(
    error,
    t(($) => $['api.actionFailed'], { ns: 'common' }),
  )
  useEffect(() => {
    mutate()
  }, [mutate])
  if (!isError)
    return (
      <main className="flex h-full items-center justify-center">
        <LoadingPlaceholder />
      </main>
    )
  return (
    <main className="flex h-full flex-col items-center justify-center gap-4 p-6">
      <p role="alert">{message}</p>
      <Button
        onClick={() => {
          const target = resolveWebAppAccountReturn(redirect)
          cancelWebAppAccountLogin(redirect)
          window.location.replace(target?.url || `${basePath}/`)
        }}
      >
        {t(($) => $['login.backToHome'], { ns: 'share' })}
      </Button>
    </main>
  )
}
