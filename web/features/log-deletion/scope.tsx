import type {
  LogDeletionTaskResponse,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { formatLocalizedDateTime } from '@/features/log-export/utils'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'

const annotationLabels = {
  all: 'filter.annotation.all',
  annotated: 'filter.annotated',
  not_annotated: 'filter.annotation.not_annotated',
} as const

export function LogDeletionScope({
  filters,
  identities,
  timezone,
}: {
  filters: LogDeletionTaskResponse['filters']
  identities?: LogExportIdentityLabel[]
  timezone: string
}) {
  const { t } = useTranslation(['appLog'])
  const locale = useLocale()
  const start = filters.log_kind === 'workflow' ? filters.created_at__after : filters.start
  const end = filters.log_kind === 'workflow' ? filters.created_at__before : filters.end
  const status = filters.log_kind === 'workflow' ? filters.status : null
  const userLabels = logIdentityLabels(filters, identities ?? []).map((label, index) => {
    const type =
      index < filters.end_user_ids.length ? 'filter.identityEndUser' : 'filter.identityAccount'
    return `${label} (${t(($) => $[type], { ns: 'appLog' })})`
  })

  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5 wrap-anywhere">
      <dt>{t(($) => $['filter.timeRange'], { ns: 'appLog' })}</dt>
      <dd className="text-balance break-keep">
        {t(($) => $['export.lastRange'], {
          ns: 'appLog',
          start: formatLocalizedDateTime(start, locale, timezone),
          end: formatLocalizedDateTime(end, locale, timezone),
        })}
      </dd>
      <dt>{t(($) => $['table.header.endUser'], { ns: 'appLog' })}</dt>
      <dd>
        {userLabels.length
          ? new Intl.ListFormat(locale).format(userLabels)
          : t(($) => $['filter.identitiesAll'], { ns: 'appLog' })}
      </dd>
      {filters.log_kind === 'conversation' && (
        <>
          <dt>{t(($) => $['filter.annotationStatus'], { ns: 'appLog' })}</dt>
          <dd>{t(($) => $[annotationLabels[filters.annotation_status]], { ns: 'appLog' })}</dd>
        </>
      )}
      {filters.log_kind === 'workflow' && (
        <>
          <dt>{t(($) => $['table.header.status'], { ns: 'appLog' })}</dt>
          <dd>
            {status
              ? t(($) => $[`status.${status}`], { ns: 'appLog' })
              : t(($) => $['deletion.allTerminal'], { ns: 'appLog' })}
          </dd>
        </>
      )}
    </dl>
  )
}
