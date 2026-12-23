import type { ExternalAgentVerificationResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { Badge } from '@langgenius/dify-ui/badge'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'

/** What a verified Agent Card says about the agent, shown before its details are saved. */
export function ExternalAgentVerifiedCard({
  name,
  protocol,
  iconUrl,
  authCheck,
  skills,
}: {
  name: string
  protocol?: string
  iconUrl?: string
  authCheck: ExternalAgentVerificationResponse['auth_check']
  skills: readonly { id: string; name: string }[]
}) {
  const { t } = useTranslation(['agentRoster'])

  return (
    <section
      className="space-y-3 rounded-[10px] bg-background-section px-4 py-3.5"
      aria-label={name}
    >
      <div className="flex flex-wrap items-center gap-3">
        <AppIcon
          icon={iconUrl ? { icon_type: 'link', icon: iconUrl } : undefined}
          size="medium"
          shape="circle"
          fallback={{
            content: '🔗',
            background: 'var(--color-components-icon-bg-midnight-soft)',
          }}
        />
        <div className="min-w-0 flex-1">
          <p className="system-sm-semibold wrap-break-word text-text-primary">{name}</p>
          {protocol && <p className="system-xs-regular text-text-tertiary">A2A {protocol}</p>}
        </div>
        <Badge tone="success" size="md">
          {t(($) => $['external.connection.verified'])}
        </Badge>
      </div>
      <p className="system-xs-regular text-text-secondary">
        {authCheck === 'passed_for_read_endpoint'
          ? t(($) => $['external.connection.authReadPassed'])
          : t(($) => $['external.connection.authNotExercised'])}
      </p>
      <div className="h-px bg-divider-subtle" />
      <div className="space-y-1.5">
        <p className="system-xs-regular text-text-tertiary">
          {t(($) => $['external.connection.skills'])}
        </p>
        {skills.length ? (
          <ul className="flex flex-wrap gap-1">
            {skills.map((skill, index) => (
              <li key={skill.id || index}>
                <Badge size="md">
                  <span aria-hidden className="i-ri-box-3-line size-3 shrink-0" />
                  <span className="wrap-break-word">{skill.name}</span>
                </Badge>
              </li>
            ))}
          </ul>
        ) : (
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['external.overview.emptySkills'])}
          </p>
        )}
      </div>
    </section>
  )
}
