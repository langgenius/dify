import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { TextLink } from '@/app/components/base/text-link'

type LogEmptyStateProps = {
  kind: 'agent' | 'chat' | 'completion' | 'workflow'
  webAppUrl?: string
  accessUrl?: string
}

export function LogEmptyState({ kind, webAppUrl, accessUrl }: LogEmptyStateProps) {
  const { t } = useTranslation(['appLog'])

  return (
    <div className="w-full max-w-140 rounded-2xl bg-background-section-burn px-5 py-4">
      <span className="system-md-semibold text-text-secondary">
        {t(($) => $['table.empty.element.title'])}
        <svg
          width="16"
          height="16"
          viewBox="0 0 16 16"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
          aria-hidden="true"
          className="relative -inset-s-1.5 -top-3 inline"
        >
          <path
            d="M5 6.5V5M8.93934 7.56066L10 6.5M10.0103 11.5H11.5103"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </span>
      <div className="mt-2 system-sm-regular text-text-tertiary">
        <p>{t(($) => $[`table.empty.element.${kind}`])}</p>
        <p>{t(($) => $['table.empty.element.filters'])}</p>
        {(webAppUrl || accessUrl) && (
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
            {webAppUrl && (
              <TextLink href={webAppUrl} target="_blank">
                {t(($) => $['table.empty.element.openWebApp'])}
              </TextLink>
            )}
            {accessUrl && (
              <TextLink render={<Link to={accessUrl} />}>
                {t(($) => $['table.empty.element.accessMethods'])}
              </TextLink>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
