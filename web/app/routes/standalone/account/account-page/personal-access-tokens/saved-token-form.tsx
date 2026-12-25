import type { PersonalAccessTokenResponse } from '@dify/contracts/api/console/account/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import TokenForm from './token-form'

export type SavedTokenFormPayload = {
  token: PersonalAccessTokenResponse
  duplicate: boolean
}

export default function SavedTokenForm({
  token,
  duplicate,
  onSaved,
}: SavedTokenFormPayload & { onSaved: () => void }) {
  const { t } = useTranslation(['accountSettings', 'common'])
  const [sessionVersion, setSessionVersion] = useState<number | null>(null)
  const query = useQuery(
    consoleQuery.account.personalAccessTokens.byTokenId.get.queryOptions({
      meta: { errorToast: false },
      input: { params: { token_id: token.id } },
    }),
  )
  const loadErrorMessage = useRequestErrorMessage(
    query.error,
    t(($) => $['resourceAccessToken.loadError']),
  )
  return (
    <>
      {query.data && query.isError && (
        <p role="alert" className="px-6 text-text-warning">
          {loadErrorMessage}
        </p>
      )}
      <TokenForm
        key={sessionVersion ?? 'initial'}
        listedToken={token}
        initial={query.data}
        loadError={
          !query.data && query.isError ? (
            <div role="alert" className="px-6 pb-6">
              {loadErrorMessage}
              <Button onClick={() => query.refetch()}>
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </Button>
            </div>
          ) : undefined
        }
        duplicate={duplicate}
        onSaved={onSaved}
        onReload={async () => {
          const result = await query.refetch()
          if (result.isSuccess) setSessionVersion(result.data.token.version)
        }}
      />
    </>
  )
}
