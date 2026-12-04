'use client'

import type { ConnectionProvider } from './model'
import { useTranslation } from 'react-i18next'
import { useGetLanguage } from '@/context/i18n'
import Link from '@/next/link'
import { getConnectionProviderLabel } from './model'
import ProviderIcon from './provider-icon'

export default function ProviderHeader({ provider }: { provider: ConnectionProvider }) {
  const { t } = useTranslation(['app'])
  const language = useGetLanguage()
  const name = getConnectionProviderLabel(provider, language)

  return (
    <header className="flex flex-col items-start gap-4 px-5 pt-3.5 pb-4 sm:px-8">
      <Link
        href="/connections"
        className="inline-flex items-center gap-1 rounded-md system-sm-medium text-text-tertiary hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        <span className="i-ri-arrow-left-line size-3.5" aria-hidden="true" />
        {t(($) => $['endUser.connections'], { ns: 'app' })}
      </Link>
      <div className="flex min-w-0 items-center gap-4">
        <ProviderIcon provider={provider} size="large" />
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="title-3xl-semi-bold wrap-anywhere text-text-primary">{name}</h1>
          <p className="system-sm-regular text-text-tertiary">
            {t(($) => $['endUser.providerConnectionsDescription'], {
              ns: 'app',
              provider: name,
            })}
          </p>
        </div>
      </div>
    </header>
  )
}
