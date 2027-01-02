import type { EndUserApp } from './model'
import { useTranslation } from 'react-i18next'
import EndUserAppCard, { EndUserAppCardSkeleton } from './app-card'

type Props = {
  apps: readonly EndUserApp[]
  authSession: number
  loading?: boolean
}

export default function AppGrid({ apps, authSession, loading }: Props) {
  const { t } = useTranslation(['common'])

  if (loading) {
    return (
      <div
        role="status"
        aria-label={t(($) => $.loading, { ns: 'common' })}
        className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4"
      >
        {Array.from({ length: 4 }, (_, index) => (
          <EndUserAppCardSkeleton key={index} />
        ))}
      </div>
    )
  }

  return (
    <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
      {apps.map((app) => (
        <EndUserAppCard key={app.id} app={app} authSession={authSession} />
      ))}
    </ul>
  )
}
