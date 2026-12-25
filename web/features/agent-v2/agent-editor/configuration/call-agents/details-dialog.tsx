import type { CallAgentDetailsTarget } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { skipToken, useQuery } from '@tanstack/react-query'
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
import { getHttpErrorStatus, isTransientHttpError } from '@/service/http-error'
import { useWorkflowConfig } from '../config-context'
import { CallAgentDetailsContent } from './details-content'
import { callAgentCardOptions } from './queries'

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
        {target.kind === 'external' && target.state !== 'available' ? (
          <ExternalCallAgentDetails agentId={target.id} />
        ) : (
          <PublishedCallAgentDetails parentAgentId={parentAgentId} target={target} />
        )}
      </DialogBody>
    </DialogContent>
  )
}

function CallAgentDetailsStatus({
  query,
}: {
  query: {
    isPending: boolean
    isFetchedAfterMount: boolean
    isFetching: boolean
    error: unknown
    refetch: () => Promise<unknown>
  }
}) {
  const { t } = useTranslation(['agentRoster', 'agentV2', 'common'])
  if (query.isPending && !query.isFetchedAfterMount) return <LoadingPlaceholder className="h-60" />

  const status = getHttpErrorStatus(query.error)
  const canRetry = status === undefined || isTransientHttpError(query.error)
  const message = canRetry
    ? t(($) => $['errorBoundary.title'], { ns: 'common' })
    : status === 401 || status === 403
      ? t(($) => $['agentDetail.configure.callAgents.status.forbidden'], { ns: 'agentV2' })
      : t(($) => $['external.workflow.detailUnavailable'])

  return (
    <div className="flex items-center gap-2 py-3">
      <p role="status" className="system-sm-regular text-text-tertiary">
        {message}
      </p>
      {canRetry && (
        <Button size="sm" loading={query.isFetching} onClick={() => void query.refetch()}>
          {t(($) => $['operation.retry'], { ns: 'common' })}
        </Button>
      )}
    </div>
  )
}

function PublishedCallAgentDetails({ parentAgentId, target }: CallAgentDetailsDialogProps) {
  const { t } = useTranslation(['agentRoster'])
  const { formatTime } = useTimestamp()
  const workflow = useWorkflowConfig()
  const details = useQuery(callAgentCardOptions(workflow ?? parentAgentId, target))
  const { data: metadata } = useQuery(
    consoleQuery.agent.byAgentId.composer.get.queryOptions({
      input: target.kind === 'dify' ? { params: { agent_id: target.id } } : skipToken,
      select: (composer) => ({
        snapshot: composer.active_config_snapshot,
        role: composer.agent.role,
      }),
      meta: { errorToast: false },
    }),
  )

  if (details.isError || !details.data) return <CallAgentDetailsStatus query={details} />
  const { card, can_edit: canEdit } = details.data
  const snapshot = metadata?.snapshot
  const publishedAt = snapshot?.id === card.version_id ? snapshot.created_at : undefined

  return (
    <CallAgentDetailsContent
      details={{
        kind: target.kind,
        name: card.name,
        role: target.role ?? metadata?.role,
        icon: target.icon,
        description: card.description,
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
        version: card.version
          ? target.kind === 'dify'
            ? `v${card.version}`
            : card.version
          : undefined,
        publishedDate: publishedAt == null ? undefined : formatTime(publishedAt, 'MMM D, YYYY'),
        editHref: canEdit
          ? target.kind === 'dify'
            ? getAgentDetailPath(target.id, 'configure')
            : getExternalAgentOverviewPath(target.id)
          : undefined,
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
      retry: false,
      meta: { errorToast: false },
    }),
  )

  if (external.isError || !external.data) return <CallAgentDetailsStatus query={external} />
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
