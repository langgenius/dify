import type { BadgeTone } from '@langgenius/dify-ui/badge'
import type { AppIconProps } from '@/app/components/base/app-icon'
import type { ExternalAgentSkill } from '@/features/agent-v2/external-agent/model'
import { Badge } from '@langgenius/dify-ui/badge'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import Link from '@/next/link'
import styles from './details-layout.module.css'
import { CallAgentDetailsSkills } from './details-skills'

type CallAgentDetailsView = {
  kind: 'dify' | 'external'
  name: string
  role?: string | null
  icon?: AppIconProps['icon']
  description: string
  status: string
  statusTone: BadgeTone
  inputFormats: string[]
  outputFormats: string[]
  skills: ExternalAgentSkill[]
  version?: string
  publishedDate?: string
  editHref?: string
}

function DefaultFormats({
  label,
  hint,
  formats,
}: {
  label: string
  hint: string
  formats: string[]
}) {
  const labelId = useId()
  return (
    <div className="flex flex-wrap items-center gap-1 system-xs-regular text-text-tertiary">
      <span id={labelId}>{label}</span>
      <Infotip>
        <InfotipTrigger aria-labelledby={labelId} />
        <InfotipContent aria-labelledby={labelId}>{hint}</InfotipContent>
      </Infotip>
      <span className="px-0.5 system-xs-medium text-text-secondary">
        {formats.join(', ') || '—'}
      </span>
    </div>
  )
}

export function CallAgentDetailsContent({ details }: { details: CallAgentDetailsView }) {
  const { t } = useTranslation(['agentRoster', 'agentV2', 'workflowAgent'])
  const isExternal = details.kind === 'external'
  const description = details.description.trim()

  return (
    <div className="pt-3 pb-9">
      <div className="flex flex-wrap items-center gap-4 pb-6">
        <AppIcon
          icon={details.icon}
          shape="circle"
          size="xl"
          className="shrink-0"
          fallback={
            isExternal
              ? { content: '🔗', background: 'var(--color-components-icon-bg-midnight-soft)' }
              : { content: '🤖', background: 'var(--color-components-icon-bg-violet-soft)' }
          }
        />
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="title-2xl-semi-bold font-bold wrap-break-word text-text-primary">
              {details.name}
            </h2>
            <Badge tone={details.statusTone} size="md">
              {details.status}
            </Badge>
          </div>
          <div className="flex flex-wrap items-center gap-2 system-sm-regular">
            <span className="text-text-tertiary">
              {isExternal
                ? t(($) => $['external.overview.type'])
                : t(($) => $['roster.callAgentDetails.dify'])}
            </span>
            {details.role && (
              <>
                <span aria-hidden className="h-3 w-px bg-divider-deep" />
                <span className="wrap-break-word text-text-secondary">{details.role}</span>
              </>
            )}
          </div>
        </div>
        {details.editHref && (
          <Link
            href={details.editHref}
            className={buttonVariants({ variant: 'secondary', size: 'small' })}
            target="_blank"
            rel="noopener noreferrer"
          >
            {t(($) => $['nodes.agent.roster.editInConsole'], { ns: 'workflowAgent' })}
          </Link>
        )}
      </div>
      <div className={styles.columns}>
        <div className="flex min-w-0 flex-col gap-8">
          {description && (
            <section className="flex flex-col gap-2">
              <h2 className="body-lg-regular font-medium text-text-secondary">
                {t(($) => $['external.overview.about'])}
              </h2>
              <p className="body-md-regular wrap-break-word text-text-secondary">{description}</p>
              <div className="flex flex-wrap gap-x-5 gap-y-2">
                <DefaultFormats
                  label={t(($) => $['external.overview.defaultInputFormats'])}
                  hint={t(($) => $['external.overview.defaultInputFormatsHint'])}
                  formats={details.inputFormats}
                />
                <DefaultFormats
                  label={t(($) => $['external.overview.defaultOutputFormats'])}
                  hint={t(($) => $['external.overview.defaultOutputFormatsHint'])}
                  formats={details.outputFormats}
                />
              </div>
            </section>
          )}
          <CallAgentDetailsSkills skills={details.skills} />
        </div>
        <Collapsible defaultOpen className="min-w-0 rounded-xl bg-background-section p-4">
          <h2>
            <CollapsibleTrigger className="group flex w-full items-center gap-1.5 rounded-sm text-start system-sm-semibold text-text-primary">
              <span
                aria-hidden
                className="i-ri-file-text-line size-3.5 shrink-0 text-text-tertiary"
              />
              {t(($) => $['roster.callAgentDetails.publishedVersion'])}
              <span
                aria-hidden
                className="ms-auto i-ri-arrow-down-s-line size-4 shrink-0 text-text-tertiary group-data-panel-open:rotate-180"
              />
            </CollapsibleTrigger>
          </h2>
          <CollapsiblePanel>
            <dl className="mt-3.5 space-y-2 system-xs-regular">
              <div className={styles.versionRow}>
                <dt className="text-text-tertiary">
                  {t(($) => $['agentDetail.access.workflow.table.version'], { ns: 'agentV2' })}
                </dt>
                <dd className="wrap-break-word text-text-secondary">{details.version || '—'}</dd>
              </div>
              <div className={styles.versionRow}>
                <dt className="text-text-tertiary">{t(($) => $['roster.filters.published'])}</dt>
                <dd className="text-text-secondary">{details.publishedDate || '—'}</dd>
              </div>
            </dl>
          </CollapsiblePanel>
        </Collapsible>
      </div>
    </div>
  )
}
