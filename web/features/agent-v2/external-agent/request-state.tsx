import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getHttpErrorStatus } from '@/service/http-error'

export function ExternalAgentRequestState({
  pending = false,
  forbidden = false,
  error,
  retry,
  retrying = false,
}: {
  pending?: boolean
  forbidden?: boolean
  error?: unknown
  retry?: () => void
  retrying?: boolean
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  if (pending)
    return <LoadingPlaceholder className="flex-1" label={t(($) => $['external.api.loading'])} />

  const status = getHttpErrorStatus(error)
  const denied = forbidden || status === 403
  const missing = status === 404 || status === 410
  if (!denied && !error) return null
  return (
    <div
      role="alert"
      className="flex min-h-40 flex-col items-center justify-center gap-3 px-4 py-8 text-center system-sm-regular text-text-tertiary"
    >
      <p>
        {denied
          ? t(($) => $['external.api.noAccess'])
          : missing
            ? t(($) => $['external.api.notFound'])
            : t(($) => $['errorBoundary.title'], { ns: 'common' })}
      </p>
      {!denied && !missing && retry && (
        <Button size="small" loading={retrying} onClick={retry}>
          {t(($) => $['operation.retry'], { ns: 'common' })}
        </Button>
      )}
    </div>
  )
}
