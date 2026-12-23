import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ResourceCard,
  ResourceCardDescription,
  ResourceCardFooter,
  ResourceCardFooterSeparator,
  ResourceCardFooterText,
  ResourceCardHeader,
  ResourceCardHeading,
  ResourceCardLink,
  ResourceCardStat,
  ResourceCardTags,
  ResourceCardTitle,
} from '@/app/components/base/resource-card'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { KnowledgeSpaceIcon } from '../components/knowledge-space-icon'
import { newKnowledgeOverviewPath } from '../routes'
import { KnowledgeSpaceActions } from './knowledge-space-actions'
import { KnowledgeSpaceCardTags } from './knowledge-space-card-tags'

function getBuiltinIconName(iconRef: string | undefined) {
  if (!iconRef?.startsWith('builtin:')) return undefined
  return iconRef.slice('builtin:'.length).replaceAll('-', ' ')
}

export function KnowledgeSpaceCard({
  knowledgeSpace,
  onDelete,
  onOpenTagManagement,
  highlighted = false,
}: {
  knowledgeSpace: KnowledgeFsSpaceListItemResponse
  onDelete: (item: HTMLLIElement | null) => void
  onOpenTagManagement: () => void
  highlighted?: boolean
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeOverview'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const itemRef = useRef<HTMLLIElement>(null)
  const nameId = useId()
  const descriptionId = useId()
  const linkedAppsDescriptionId = useId()
  const summary = knowledgeSpace.technical_summary
  const name = summary?.name ?? knowledgeSpace.control_space_id
  const linkedApps = knowledgeSpace.linked_apps
  const iconName = getBuiltinIconName(summary?.icon ?? undefined)
  const updatedAt = Date.parse(knowledgeSpace.updated_at)
  const formattedUpdatedAt = Number.isNaN(updatedAt)
    ? knowledgeSpace.updated_at
    : formatTimeFromNow(updatedAt)

  const href = newKnowledgeOverviewPath(knowledgeSpace.control_space_id)
  const intentHandlers = usePrefetchOnIntent({
    href,
    enabled: Boolean(knowledgeSpace.control_space_id) && knowledgeSpace.state === 'active',
    getQueries: () => [
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.get.queryOptions({
        input: { params: { control_space_id: knowledgeSpace.control_space_id } },
      }),
    ],
  })

  return (
    <ResourceCard ref={itemRef} highlighted={highlighted}>
      <ResourceCardLink
        render={<Link href={href} />}
        aria-labelledby={nameId}
        aria-describedby={`${descriptionId} ${linkedAppsDescriptionId}`}
        {...intentHandlers}
      >
        <ResourceCardHeader>
          <div title={iconName} className="relative shrink-0">
            <KnowledgeSpaceIcon
              background={summary?.icon_background}
              icon={summary?.icon}
              size="large"
            />
          </div>
          <ResourceCardHeading>
            <ResourceCardTitle id={nameId}>{name}</ResourceCardTitle>
          </ResourceCardHeading>
        </ResourceCardHeader>
        <ResourceCardDescription id={descriptionId}>
          {summary?.description || t(($) => $.noDescription)}
        </ResourceCardDescription>
      </ResourceCardLink>
      <KnowledgeSpaceActions
        knowledgeSpace={knowledgeSpace}
        onDelete={() => onDelete(itemRef.current)}
      />
      <ResourceCardTags>
        <KnowledgeSpaceCardTags
          knowledgeSpace={knowledgeSpace}
          onOpenTagManagement={onOpenTagManagement}
        />
      </ResourceCardTags>
      <ResourceCardFooter className="gap-3">
        <ResourceCardStat icon="i-ri-file-text-fill">
          {summary?.document_count ?? 0}
        </ResourceCardStat>
        <ResourceCardStat icon="i-ri-robot-2-fill">
          <span aria-hidden>{linkedApps}</span>
          <span id={linkedAppsDescriptionId} className="sr-only">
            {t(($) => $['overview.linkedApps'], { ns: 'knowledgeOverview' })}: {linkedApps}
          </span>
        </ResourceCardStat>
        <ResourceCardFooterSeparator className="text-divider-deep">/</ResourceCardFooterSeparator>
        <ResourceCardFooterText>
          {t(($) => $.updated, { date: formattedUpdatedAt })}
        </ResourceCardFooterText>
      </ResourceCardFooter>
    </ResourceCard>
  )
}
