import type { GetAccountProfileResponse } from '@dify/contracts/api/console/account/types.gen'
import type { Metadata } from '@/next'
import { useEffect, useState } from 'react'
import { getBrowserLocale } from '@/features/app-access-error/locale'
import AppNotAccessible from '@/features/app-access-error/view'
import { getTranslation } from '@/i18n/server'
import { consoleClient } from '@/service/console'

export async function generateMetadata(): Promise<Metadata> {
  const languages = typeof navigator !== 'undefined' ? [...navigator.languages] : ['en-US']
  const locale = getBrowserLocale(languages)
  const { t } = await getTranslation(locale, 'share')
  return {
    title: {
      absolute: t(($) => $['appNotAccessible.documentTitle']),
    },
    robots: { index: false },
  }
}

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

  const clientIp =
    typeof document !== 'undefined'
      ? document.documentElement.dataset.appUnavailableIp || undefined
      : undefined
  return <AppNotAccessible account={account} syncDocument clientIp={clientIp} />
}
