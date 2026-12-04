'use client'

import type { ReactNode } from 'react'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import Header from '@/app/components/auth-shell/header'
import { MAIN_CONTENT_ID, SkipLink } from '@/app/components/main-nav/skip-link'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

export default function MigrateConversationsLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation(['common'])
  const [year] = useState(() => new Date().getFullYear())
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())

  return (
    <div className="flex min-h-dvh w-full bg-background-default-burn p-1">
      <SkipLink>{t(($) => $['navigation.skipToMain'], { ns: 'common' })}</SkipLink>
      <div className="flex min-w-0 flex-1 flex-col rounded-lg border border-effects-highlight bg-background-default-subtle">
        <Header compact className="flex-wrap gap-2 ps-6 pe-3 pt-4 pb-3" />
        <main
          id={MAIN_CONTENT_ID}
          tabIndex={-1}
          className="flex min-h-0 flex-1 items-center justify-center px-6 py-8 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid lg:pt-0 lg:pb-30"
        >
          {children}
        </main>
        {!systemFeatures.branding.enabled && (
          <footer className="px-6 pt-2 pb-6 text-center system-xs-regular text-text-tertiary">
            {t(($) => $['workspace.create.copyright'], { ns: 'common', year })}
          </footer>
        )}
      </div>
    </div>
  )
}
