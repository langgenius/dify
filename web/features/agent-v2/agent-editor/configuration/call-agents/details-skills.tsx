import type { ExternalAgentSkill } from '@/features/agent-v2/external-agent/model'
import { Badge } from '@langgenius/dify-ui/badge'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useTranslation } from 'react-i18next'

function CallAgentSkill({ skill }: { skill: ExternalAgentSkill }) {
  const { t } = useTranslation(['agentRoster'])
  const inputFormats = skill.inputFormats?.join(', ')
  const outputFormats = skill.outputFormats?.join(', ')

  return (
    <Collapsible defaultOpen className="px-4">
      <h3 className="pt-3 pb-1">
        <CollapsibleTrigger className="group flex w-full items-center justify-between gap-2 rounded-sm text-start system-md-semibold text-text-primary">
          <span className="min-w-0 wrap-break-word">{skill.name}</span>
          <span
            aria-hidden
            className="i-ri-arrow-down-s-line size-4 shrink-0 text-text-tertiary group-data-panel-open:rotate-180"
          />
        </CollapsibleTrigger>
      </h3>
      <CollapsiblePanel>
        <div className="flex flex-col gap-3 pb-3">
          <div className="space-y-1">
            {skill.description && (
              <p className="system-sm-regular wrap-break-word text-text-tertiary">
                {skill.description}
              </p>
            )}
            {skill.tags.length > 0 && (
              <ul className="flex flex-wrap gap-1">
                {[...new Set(skill.tags)].map((tag) => (
                  <Badge key={tag} render={<li />}>
                    {tag}
                  </Badge>
                ))}
              </ul>
            )}
          </div>
          {(inputFormats || outputFormats) && (
            <dl className="flex flex-wrap gap-x-6 gap-y-2 system-xs-regular">
              {inputFormats && (
                <div className="flex flex-wrap gap-2">
                  <dt className="text-text-tertiary">
                    {t(($) => $['external.overview.inputFormats'])}
                  </dt>
                  <dd className="text-text-secondary">{inputFormats}</dd>
                </div>
              )}
              {outputFormats && (
                <div className="flex flex-wrap gap-2">
                  <dt className="text-text-tertiary">
                    {t(($) => $['external.overview.outputFormats'])}
                  </dt>
                  <dd className="text-text-secondary">{outputFormats}</dd>
                </div>
              )}
            </dl>
          )}
          {skill.examples.length > 0 && (
            <Collapsible>
              <CollapsibleTrigger className="group flex w-fit items-center gap-1 rounded-sm text-start system-xs-regular text-text-tertiary">
                {t(($) => $['external.overview.examples'])}
                <span
                  aria-hidden
                  className="i-ri-arrow-right-s-fill size-4 shrink-0 text-text-quaternary group-data-panel-open:rotate-90 rtl:-scale-x-100"
                />
              </CollapsibleTrigger>
              <CollapsiblePanel>
                <ul className="mt-2 space-y-1 rounded-lg bg-background-section p-3 system-sm-regular text-text-secondary">
                  {[...new Set(skill.examples)].map((example) => (
                    <li key={example}>{example}</li>
                  ))}
                </ul>
              </CollapsiblePanel>
            </Collapsible>
          )}
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}

export function CallAgentDetailsSkills({ skills }: { skills: ExternalAgentSkill[] }) {
  const { t } = useTranslation(['agentRoster'])
  return (
    <section>
      <h2 className="flex items-center gap-2 pb-2 body-lg-regular font-medium text-text-secondary">
        {t(($) => $['external.overview.skills'])}
        <span className="system-sm-regular text-text-quaternary">{skills.length}</span>
      </h2>
      {skills.length > 0 ? (
        <div className="divide-y divide-divider-subtle overflow-clip rounded-xl border border-divider-regular">
          {skills.map((skill) => (
            <CallAgentSkill key={`${skill.id}:${skill.name}`} skill={skill} />
          ))}
        </div>
      ) : (
        <p className="rounded-lg bg-background-section p-3 text-center system-xs-regular text-text-tertiary">
          {t(($) => $['external.overview.emptySkills'])}
        </p>
      )}
    </section>
  )
}
