import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import useDocumentTitle from '@/hooks/use-document-title'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'

const ActivateForm = () => {
  const navigate = useNavigate()
  const { t } = useTranslation(['login', 'common'])
  const [searchParams] = useSearchParams()
  const workspaceID = searchParams.get('workspace_id')
  const email = searchParams.get('email')
  const token = searchParams.get('token')

  const checkParams = {
    url: '/activate/check',
    params: {
      ...(workspaceID && { workspace_id: workspaceID }),
      ...(email && { email }),
      token,
    },
  }
  const {
    data: checkRes,
    error,
    isError,
    isFetching,
    refetch,
  } = useQuery(
    consoleQuery.activate.check.get.queryOptions({
      input: token ? { query: { ...checkParams.params, token } } : skipToken,
      retry: false,
      meta: { errorToast: false },
    }),
  )
  const errorMessage = useRequestErrorMessage(
    error,
    t(($) => $['api.actionFailed'], { ns: 'common' }),
  )
  const isInvalid = !token || checkRes?.is_valid === false
  useDocumentTitle(
    isInvalid ? t(($) => $.invalid, { ns: 'login' }) : t(($) => $.setYourAccount, { ns: 'login' }),
  )

  useEffect(() => {
    if (checkRes?.is_valid) {
      const params = new URLSearchParams(searchParams)
      params.set('email', encodeURIComponent(checkRes.data?.email ?? ''))
      params.set('workspace_id', encodeURIComponent(checkRes.data?.workspace_id ?? ''))
      params.set('invite_token', encodeURIComponent(token as string))
      void navigate(`/signin?${params.toString()}`, { replace: true })
    }
  }, [checkRes, navigate, searchParams, token])

  return (
    <>
      {!isInvalid && !checkRes && isError && (
        <div className="flex flex-col items-center gap-3">
          <p role="alert" className="text-center system-sm-regular text-text-tertiary">
            {errorMessage}
          </p>
          <Button loading={isFetching} onClick={() => void refetch()}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {!isInvalid && !checkRes && !isError && <LoadingPlaceholder />}
      {isInvalid && (
        <div className="flex flex-col">
          <div className="mx-auto w-full">
            <div className="mb-3 flex h-20 w-20 items-center justify-center rounded-[20px] border border-divider-regular bg-components-option-card-option-bg p-5 text-[40px] font-bold shadow-lg">
              🤷‍♂️
            </div>
            <h2 className="text-[32px] font-bold text-text-primary">
              {t(($) => $.invalid, { ns: 'login' })}
            </h2>
          </div>
          <div className="mx-auto mt-6 w-full">
            <a
              href="https://dify.ai"
              className={cn(buttonVariants({ variant: 'primary' }), 'w-full text-sm!')}
            >
              {t(($) => $.explore, { ns: 'login' })}
            </a>
          </div>
        </div>
      )}
    </>
  )
}

export default ActivateForm
