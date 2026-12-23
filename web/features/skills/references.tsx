'use client'

import type { SkillReferenceResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'

export function SkillReferencesPanel({
  compact = false,
  embedded = false,
  enabled = true,
  maxHeight,
  referenceCount,
  skillId,
  testId,
  visibleLimit,
}: {
  compact?: boolean
  embedded?: boolean
  enabled?: boolean
  maxHeight?: string
  referenceCount: number
  skillId: string
  testId?: string
  visibleLimit?: number
}) {
  const { t } = useTranslation(['skill'])
  const referencesQuery = useQuery({
    ...consoleQuery.workspaces.current.skills.bySkillId.references.get.queryOptions({
      input: {
        params: {
          skill_id: skillId,
        },
      },
      enabled,
    }),
    refetchOnMount: 'always',
  })
  const references = referencesQuery.data?.data ?? []

  if (referencesQuery.isPending) {
    return (
      <SkillReferencesListSkeleton
        count={referenceCount}
        embedded={embedded}
        maxHeight={maxHeight}
        visibleLimit={visibleLimit}
      />
    )
  }

  if (references.length === 0) {
    return (
      <div
        className={cn(
          'py-2 system-xs-regular text-text-quaternary',
          embedded ? 'w-full px-1' : 'w-max',
        )}
      >
        {t(($) => $['skillManagement.detail.referencedBy'], { count: 0 })}
      </div>
    )
  }

  return (
    <SkillReferencesList
      compact={compact}
      embedded={embedded}
      maxHeight={maxHeight}
      references={references}
      testId={testId}
      visibleLimit={visibleLimit}
    />
  )
}

function SkillReferencesListFrame({
  className,
  compact,
  embedded,
  ...props
}: ComponentProps<'div'> & { compact: boolean; embedded: boolean }) {
  return (
    <div
      className={cn(
        compact
          ? cn(
              'flex flex-col gap-px',
              !embedded && 'rounded-xl border border-divider-subtle p-0.75',
            )
          : 'w-max max-w-120 space-y-0.5 py-1',
        className,
      )}
      {...props}
    />
  )
}

export function SkillReferencesListSkeleton({
  count,
  embedded = false,
  maxHeight,
  visibleLimit,
}: {
  count: number
  embedded?: boolean
  maxHeight?: string
  visibleLimit?: number
}) {
  const { t } = useTranslation(['common'])
  const rowCount = visibleLimit != null && count > visibleLimit ? visibleLimit + 1 : count

  return (
    <SkillReferencesListFrame
      compact
      embedded={embedded}
      role="status"
      aria-label={t(($) => $.loading)}
      className={maxHeight && `${maxHeight} overflow-hidden`}
    >
      {Array.from({ length: rowCount }, (_, index) => (
        <div key={index} className="flex h-7 w-full items-center gap-2 py-1 ps-1 pe-2">
          <Skeleton className="size-6 rounded-md" />
          <SkeletonText className="w-2/5 system-sm-regular" />
        </div>
      ))}
    </SkillReferencesListFrame>
  )
}

export function SkillReferencesList({
  compact = false,
  embedded = false,
  maxHeight,
  references,
  testId,
  visibleLimit,
}: {
  compact?: boolean
  embedded?: boolean
  maxHeight?: string
  references: SkillReferenceResponse[]
  testId?: string
  visibleLimit?: number
}) {
  const { t } = useTranslation(['skill'])
  const [expanded, setExpanded] = useState(false)
  const hasMoreReferences = visibleLimit != null && references.length > visibleLimit
  const visibleReferences =
    hasMoreReferences && !expanded ? references.slice(0, visibleLimit) : references
  const isScrollable = Boolean(maxHeight && (expanded || visibleLimit == null))

  return (
    <SkillReferencesListFrame
      compact={compact}
      embedded={embedded}
      data-testid={testId}
      data-scrollable={isScrollable ? true : undefined}
      className={cn(isScrollable && `${maxHeight} overflow-y-auto`)}
    >
      {visibleReferences.map((reference) => (
        <SkillReferenceItem
          key={`${reference.type}:${reference.agent_id}:${reference.workflow_id ?? ''}:${reference.node_id ?? ''}`}
          compact={compact}
          reference={reference}
        />
      ))}
      {hasMoreReferences && !expanded && (
        <button
          type="button"
          className={cn(
            'flex h-7 items-center justify-center rounded-md px-2 system-xs-medium text-text-accent outline-hidden hover:bg-state-accent-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
            !compact && 'w-full',
          )}
          onClick={() => setExpanded(true)}
        >
          {t(($) => $['skillManagement.detail.showMoreReferences'], {
            count: references.length - visibleReferences.length,
          })}
        </button>
      )}
    </SkillReferencesListFrame>
  )
}

function SkillReferenceItem({
  compact = false,
  reference,
}: {
  compact?: boolean
  reference: SkillReferenceResponse
}) {
  const isWorkflowAgent = reference.type === 'workflow_agent_node'

  if (!isWorkflowAgent) {
    const title = reference.display_name || reference.name
    return (
      <Link
        href={`/agents/${reference.agent_id}/configure`}
        target="_blank"
        rel="noreferrer"
        className={cn(
          'group/reference flex min-w-0 items-center gap-2 outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          compact ? 'h-7 w-full rounded-md py-1 ps-1 pe-2' : 'h-8 w-fit max-w-120 rounded-lg px-2',
        )}
      >
        <span aria-hidden className="shrink-0">
          <AppIcon
            size="tiny"
            icon={{
              icon_type: reference.agent_icon_type,
              icon: reference.agent_icon,
              icon_url: reference.agent_icon,
              icon_background: reference.agent_icon_background,
            }}
            fallback={{
              content: <span className="i-ri-robot-2-line size-4 text-util-colors-blue-blue-600" />,
              background: reference.agent_icon_background,
            }}
          />
        </span>
        <span
          className={cn(
            'min-w-0 truncate system-sm-regular text-text-secondary',
            compact ? 'flex-1' : 'max-w-63',
          )}
        >
          {title}
        </span>
        <span
          aria-hidden
          className={cn(
            'i-ri-external-link-line shrink-0 text-text-quaternary group-hover/reference:text-text-secondary group-focus-visible/reference:text-text-secondary',
            compact ? 'size-3' : 'size-4',
          )}
        />
      </Link>
    )
  }

  const workflowName = reference.workflow_name || reference.display_name || reference.name

  const workflowContent = (
    <>
      <span aria-hidden className="shrink-0">
        <AppIcon
          size="tiny"
          icon={{
            icon_type: reference.workflow_icon_type,
            icon: reference.workflow_icon,
            icon_url: reference.workflow_icon,
            icon_background: reference.workflow_icon_background,
          }}
          fallback={{
            content: <span className="i-ri-flow-chart size-4 text-util-colors-blue-blue-600" />,
            background: reference.workflow_icon_background,
          }}
        />
      </span>
      <span
        className={cn(
          'min-w-0 flex-1 truncate system-sm-regular text-text-secondary',
          !compact && 'max-w-63',
        )}
      >
        {workflowName}
      </span>
      <span
        aria-hidden
        className={cn(
          'i-ri-external-link-line shrink-0 text-text-quaternary group-hover/reference:text-text-secondary group-focus-visible/reference:text-text-secondary',
          compact ? 'size-3' : 'size-4',
        )}
      />
    </>
  )

  if (reference.app_id) {
    return (
      <Link
        href={`/app/${reference.app_id}/workflow`}
        target="_blank"
        rel="noreferrer"
        className={cn(
          'group/reference flex min-w-0 items-center gap-2 outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          compact ? 'h-7 w-full rounded-md py-1 ps-1 pe-2' : 'h-8 w-fit max-w-120 rounded-lg px-2',
        )}
      >
        {workflowContent}
      </Link>
    )
  }

  return (
    <div
      className={cn(
        'group/reference flex min-w-0 items-center gap-2 hover:bg-state-base-hover',
        compact ? 'h-7 w-full rounded-md py-1 ps-1 pe-2' : 'h-8 w-fit max-w-120 rounded-lg px-2',
      )}
    >
      {workflowContent}
    </div>
  )
}
