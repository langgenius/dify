import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import {
  KnowledgeCard,
  KnowledgeCardDescription,
  KnowledgeCardFooter,
  KnowledgeCardFooterSeparator,
  KnowledgeCardFooterText,
  KnowledgeCardHeader,
  KnowledgeCardHeading,
  KnowledgeCardLink,
  KnowledgeCardStat,
  KnowledgeCardTags,
  KnowledgeCardTitle,
} from '@/app/components/base/knowledge-card'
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
    onPrefetch: (prefetch) => {
      prefetch(
        consoleQuery.knowledgeFs.spaces.byControlSpaceId.get.queryOptions({
          input: { params: { control_space_id: knowledgeSpace.control_space_id } },
        }),
      )
    },
  })

  return (
    <KnowledgeCard ref={itemRef} highlighted={highlighted}>
      <KnowledgeCardLink
        render={<Link href={href} />}
        aria-labelledby={nameId}
        aria-describedby={`${descriptionId} ${linkedAppsDescriptionId}`}
        className="touch-manipulation"
        {...intentHandlers}
      >
        <KnowledgeCardHeader>
          <div title={iconName} className="relative shrink-0">
            <KnowledgeSpaceIcon
              background={summary?.icon_background}
              icon={summary?.icon}
              size="large"
            />
          </div>
          <KnowledgeCardHeading>
            <KnowledgeCardTitle id={nameId}>{name}</KnowledgeCardTitle>
          </KnowledgeCardHeading>
        </KnowledgeCardHeader>
        <KnowledgeCardDescription id={descriptionId}>
          {summary?.description || t(($) => $.noDescription)}
        </KnowledgeCardDescription>
      </KnowledgeCardLink>
      <KnowledgeCardTags>
        <KnowledgeSpaceCardTags
          knowledgeSpace={knowledgeSpace}
          onOpenTagManagement={onOpenTagManagement}
        />
      </KnowledgeCardTags>
      <KnowledgeCardFooter>
        <KnowledgeCardStat icon="i-ri-file-text-fill">
          {summary?.document_count ?? 0}
        </KnowledgeCardStat>
        <KnowledgeCardStat icon="i-ri-robot-2-fill">
          <span aria-hidden>{linkedApps}</span>
          <span id={linkedAppsDescriptionId} className="sr-only">
            {t(($) => $['overview.linkedApps'], { ns: 'knowledgeOverview' })}: {linkedApps}
          </span>
        </KnowledgeCardStat>
        <KnowledgeCardFooterSeparator />
        <KnowledgeCardFooterText>
          {t(($) => $.updated, { date: formattedUpdatedAt })}
        </KnowledgeCardFooterText>
      </KnowledgeCardFooter>
      <KnowledgeSpaceActions
        knowledgeSpace={knowledgeSpace}
        onDelete={() => onDelete(itemRef.current)}
      />
    </KnowledgeCard>
  )
}
