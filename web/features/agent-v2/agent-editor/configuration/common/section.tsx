'use client'

import type { ReactNode } from 'react'
import type { AgentBuildDraftChangeSection } from '../build-draft-changes-context'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { use } from 'react'
import { AgentCollaborationSectionContext } from '../../collaboration/context'
import { AgentCollaborators } from '../../collaboration/presence'
import { AgentBuildDraftChangeDot } from '../build-draft-change-dot'
import { useIsAgentBuildDraftSectionChanged } from '../build-draft-changes-context'

type ConfigureSectionProps = {
  tip?: ReactNode
  label: ReactNode
  labelId: string
  children: ReactNode
  actions?: ReactNode
  buildDraftChangeSection?: AgentBuildDraftChangeSection
  description?: ReactNode
  defaultOpen?: boolean
  headingLevel?: 'h3' | 'h4'
  panelId?: string
  rootClassName?: string
  headerClassName?: string
  panelContentClassName?: string
}

export function ConfigureSection({
  label,
  labelId,
  children,
  actions,
  buildDraftChangeSection,
  description,
  defaultOpen = true,
  headingLevel = 'h3',
  panelId,
  tip,
  rootClassName,
  headerClassName,
  panelContentClassName,
}: ConfigureSectionProps) {
  const collaborationSection = use(AgentCollaborationSectionContext)
  const Heading = headingLevel
  const hasDescription = description !== undefined && description !== null
  const hasTip = tip !== undefined && tip !== null
  const isBuildDraftChanged = useIsAgentBuildDraftSectionChanged(buildDraftChangeSection)

  return (
    <Collapsible
      render={<section />}
      defaultOpen={defaultOpen}
      className={rootClassName ?? 'gap-1 py-3'}
      aria-labelledby={labelId}
    >
      <div className={cn('flex min-h-6 items-center gap-2', headerClassName)}>
        <div className="min-w-0 flex-1">
          <div className="group/collapse-title flex min-w-0 items-center">
            <Heading className="relative min-w-0 shrink-0">
              {isBuildDraftChanged && <AgentBuildDraftChangeDot />}
              <CollapsibleTrigger className="flex h-6 min-h-0 max-w-full touch-manipulation items-center justify-start gap-0 rounded-sm system-sm-medium text-text-secondary select-none">
                <span id={labelId} className="min-w-0 truncate system-sm-semibold-uppercase">
                  {label}
                </span>
              </CollapsibleTrigger>
            </Heading>
            {hasTip && (
              <Infotip>
                <InfotipTrigger aria-labelledby={labelId} className="ms-0.5" />
                <InfotipContent aria-labelledby={labelId} className="max-w-64">
                  {tip}
                </InfotipContent>
              </Infotip>
            )}
            <span
              aria-hidden="true"
              className="i-custom-vender-solid-general-arrow-down-round-fill size-3.5 shrink-0 -rotate-90 text-text-quaternary transition-transform group-has-data-panel-open/collapse-title:rotate-0 motion-reduce:transition-none"
            />
          </div>
          {hasDescription && <p className="system-xs-regular text-text-tertiary">{description}</p>}
        </div>
        {collaborationSection && <AgentCollaborators section={collaborationSection} />}
        {actions}
      </div>
      <CollapsiblePanel id={panelId}>
        <div className={panelContentClassName}>{children}</div>
      </CollapsiblePanel>
    </Collapsible>
  )
}
