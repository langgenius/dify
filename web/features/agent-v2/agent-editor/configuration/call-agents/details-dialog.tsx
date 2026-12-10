import type { CallAgentDetailsTarget } from './types'
import { DialogBody, DialogClose, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { getAgentDetailPath } from '@/features/agent-v2/agent-detail/routes'
import {
  formatAgentMimeType,
  toExternalAgentOverview,
} from '@/features/agent-v2/external-agent/model'
import { getExternalAgentOverviewPath } from '@/features/agent-v2/external-agent/routes'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { CallAgentDetailsContent } from './details-content'

type CallAgentDetailsDialogProps = {
  parentAgentId: string
  target: CallAgentDetailsTarget
}

export function CallAgentDetailsDialogContent({
  parentAgentId,
  target,
}: CallAgentDetailsDialogProps) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const title = t(($) => $['external.connection.details'])

  return (
    <DialogContent className="max-h-[calc(100dvh-4rem)] w-320 overflow-hidden">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-divider-subtle py-2.5 ps-6 pe-4">
        <DialogTitle className="sr-only">{title}</DialogTitle>
        <span aria-hidden className="system-sm-semibold text-text-primary">
          {title}
        </span>
        <DialogClose
          render={
            <IconButton size="md" aria-label={t(($) => $['operation.close'], { ns: 'common' })}>
              <span aria-hidden className="i-ri-close-line size-4" />
            </IconButton>
          }
        />
      </div>
      <DialogBody>
        {target.kind === 'external' ? (
          <ExternalCallAgentDetails agentId={target.id} />
        ) : (
          <DifyCallAgentDetails parentAgentId={parentAgentId} target={target} />
        )}
      </DialogBody>
    </DialogContent>
  )
}

function CallAgentDetailsStatus({ pending }: { pending: boolean }) {
  const { t } = useTranslation(['agentRoster'])
  if (pending) return <LoadingPlaceholder className="h-60" />
  return (
    <p role="status" className="py-3 system-sm-regular text-text-tertiary">
      {t(($) => $['external.workflow.detailUnavailable'])}
    </p>
  )
}

function DifyCallAgentDetails({ parentAgentId, target }: CallAgentDetailsDialogProps) {
  const { t } = useTranslation(['agentRoster'])
  const { formatTime } = useTimestamp()
  const details = useQuery(
    consoleQuery.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get.queryOptions({
      input: { params: { agent_id: parentAgentId, kind: 'dify', target_id: target.id } },
      meta: { errorToast: false },
    }),
  )
  const { data: metadata } = useQuery(
    consoleQuery.agent.byAgentId.composer.get.queryOptions({
      input: { params: { agent_id: target.id } },
      select: (composer) => ({
        snapshot: composer.active_config_snapshot,
        description: composer.agent.description,
        role: composer.agent.role,
      }),
      meta: { errorToast: false },
    }),
  )

  if (!details.data) return <CallAgentDetailsStatus pending={details.isPending} />
  const { card, can_edit: canEdit } = details.data
  const snapshot = metadata?.snapshot
  const publishedAt = snapshot?.id === card.version_id ? snapshot.created_at : undefined

  return (
    <CallAgentDetailsContent
      details={{
        kind: 'dify',
        name: card.name,
        role: target.role ?? metadata?.role,
        icon: target.icon,
        description: card.description.trim() || metadata?.description || '',
        status: t(($) => $['roster.filters.published']),
        statusTone: 'success',
        inputFormats: card.input_modes.map(formatAgentMimeType),
        outputFormats: card.output_modes.map(formatAgentMimeType),
        skills: card.skills.map((skill) => ({
          id: skill.id,
          name: skill.name,
          description: skill.description,
          tags: [],
          inputFormats: skill.input_modes.map(formatAgentMimeType),
          outputFormats: skill.output_modes.map(formatAgentMimeType),
          examples: skill.examples,
        })),
        version: card.version ? `v${card.version}` : undefined,
        publishedDate: publishedAt == null ? undefined : formatTime(publishedAt, 'MMM D, YYYY'),
        editHref: canEdit ? getAgentDetailPath(target.id, 'configure') : undefined,
      }}
    />
  )
}

function ExternalCallAgentDetails({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['agentRoster'])
  const canManage = useAtomValue(isCurrentWorkspaceManagerAtom)
  const external = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: { params: { agent_id: agentId } },
      select: toExternalAgentOverview,
      meta: { errorToast: false },
    }),
  )

  if (!external.data) return <CallAgentDetailsStatus pending={external.isPending} />
  const { agent, skills, version, defaultInputFormats, defaultOutputFormats } = external.data

  return (
    <CallAgentDetailsContent
      details={{
        kind: 'external',
        name: agent.name,
        role: agent.role,
        icon: agent.icon,
        description: agent.description,
        status: agent.enabled
          ? t(($) => $['roster.filters.published'])
          : t(($) => $['external.filters.disabled']),
        statusTone: agent.enabled ? 'success' : 'neutral',
        inputFormats: defaultInputFormats,
        outputFormats: defaultOutputFormats,
        skills,
        version,
        editHref: canManage ? getExternalAgentOverviewPath(agentId) : undefined,
      }}
    />
  )
}
