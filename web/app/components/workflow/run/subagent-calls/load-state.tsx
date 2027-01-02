import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

export function CallLogLoadError({ onRetry, loading }: { onRetry: () => void; loading?: boolean }) {
  const { t } = useTranslation(['agentV2', 'common'])

  return (
    <div className="flex items-center justify-between gap-2 px-3 py-1 system-xs-regular text-text-tertiary">
      <span role="status">{t(($) => $['agentDetail.logs.loadFailed'])}</span>
      <Button variant="ghost" size="sm" loading={loading} onClick={onRetry}>
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    </div>
  )
}

// Only the owner of a loading region announces it. Rows may load concurrently.
export function CallLogLoading({ announce = false }: { announce?: boolean }) {
  const { t } = useTranslation(['common'])

  return (
    <div
      role={announce ? 'status' : undefined}
      className="flex h-8 items-center gap-1.5 px-3 system-xs-regular text-text-tertiary"
    >
      <span
        aria-hidden
        className="i-ri-loader-2-line size-3.5 animate-spin motion-reduce:animate-none"
      />
      {t(($) => $.loading)}
    </div>
  )
}
