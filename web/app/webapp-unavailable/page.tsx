import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import { useEffect, useState } from 'react'
import AppNotAccessible from '@/features/app-access-error/view'
import { consoleClient } from '@/service/console'

export default function UnavailableWebAppDocument() {
  const [account, setAccount] = useState<
    Pick<GetAccountProfileResponse, 'name' | 'avatar_url'> | undefined
  >(undefined)

  useEffect(() => {
    const controller = new AbortController()
    const timeoutId = setTimeout(() => controller.abort(), 3000)

    // Identity is optional and time-bounded so profile failures cannot block the error page.
    // `handleUnauthorizedLocally` avoids triggering Console session recovery on 401.
    void consoleClient.account.profile
      .get({}, { signal: controller.signal, context: { handleUnauthorizedLocally: true } })
      .then((profile) => {
        if (!controller.signal.aborted) {
          setAccount({ name: profile.name, avatar_url: profile.avatar_url })
        }
      })
      .catch(() => undefined)
      .finally(() => {
        clearTimeout(timeoutId)
      })

    return () => {
      clearTimeout(timeoutId)
      controller.abort()
    }
  }, [])

  const { appUnavailableIp, appUnavailableStatus } = document.documentElement.dataset
  return (
    <AppNotAccessible
      account={account}
      syncDocument
      clientIp={appUnavailableIp || undefined}
      quotaDisabled={appUnavailableStatus === '403'}
    />
  )
}
