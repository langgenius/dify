'use client'

import type {
  AgentAppReferenceResponse,
  AgentReferencingWorkflowResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { getReferencedAppPath, referencingApps } from '@/features/agent-v2/agent-references'
import useTimestamp from '@/hooks/use-timestamp'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'

type WorkflowReferencesTableProps = {
  agentId: string
  enabled?: boolean
}

const workflowTableColSpan = 5

export function WorkflowReferencesTable({ agentId, enabled = true }: WorkflowReferencesTableProps) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const workflowReferencesQuery = useQuery(
    consoleQuery.agent.byAgentId.referencingWorkflows.get.queryOptions({
      input: {
        params: {
          agent_id: agentId,
        },
      },
      enabled,
    }),
  )
  const references = referencingApps(
    agentId,
    workflowReferencesQuery.data?.data,
    workflowReferencesQuery.data?.agent_app_references,
  )

  return (
    <div className="min-w-0 overflow-x-auto">
      <h3
        id="agent-workflow-access-title"
        className="mb-3 flex items-center gap-2 system-md-semibold text-text-primary"
      >
        {t(($) => $['external.overview.usedInApps'], { ns: 'agentRoster' })}
        {enabled && workflowReferencesQuery.isSuccess && (
          <span className="system-sm-regular text-text-tertiary">{references.length}</span>
        )}
      </h3>
      <table className="w-full min-w-200 table-fixed border-collapse">
        <colgroup>
          <col />
          <col className="w-40" />
          <col className="w-32" />
          <col className="w-51" />
          <col className="w-36" />
        </colgroup>
        <thead>
          <tr className="h-7 rounded-lg bg-background-section-burn system-xs-semibold-uppercase text-text-tertiary">
            <th scope="col" className="rounded-s-lg px-3">
              {t(($) => $['agentDetail.access.workflow.table.name'])}
            </th>
            <th scope="col" className="px-3">
              {t(($) => $['agentDetail.access.workflow.table.version'])}
            </th>
            <th scope="col" className="px-3">
              {t(($) => $['agentDetail.access.workflow.table.nodes'])}
            </th>
            <th scope="col" className="px-3">
              {t(($) => $['agentDetail.access.workflow.table.lastUpdated'])}
            </th>
            <th scope="col" className="rounded-e-lg px-3">
              {t(($) => $['agentDetail.access.workflow.table.actions'])}
            </th>
          </tr>
        </thead>
        <tbody className="system-sm-regular text-text-secondary">
          {enabled && workflowReferencesQuery.isPending && (
            <WorkflowAccessStateRow>{tCommon(($) => $.loading)}</WorkflowAccessStateRow>
          )}
          {enabled && workflowReferencesQuery.isError && (
            <WorkflowAccessStateRow>
              <div className="flex items-center justify-center gap-2">
                <span>{tCommon(($) => $['errorBoundary.title'])}</span>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    void workflowReferencesQuery.refetch()
                  }}
                >
                  {tCommon(($) => $['operation.retry'])}
                </Button>
              </div>
            </WorkflowAccessStateRow>
          )}
          {enabled && workflowReferencesQuery.isSuccess && references.length === 0 && (
            <WorkflowAccessStateRow>
              {t(($) => $['external.overview.emptyApps'], { ns: 'agentRoster' })}
            </WorkflowAccessStateRow>
          )}
          {enabled &&
            workflowReferencesQuery.isSuccess &&
            references.map((reference) => (
              <WorkflowAccessRow key={reference.app_id} reference={reference} />
            ))}
        </tbody>
      </table>
    </div>
  )
}

function WorkflowAccessRow({
  reference,
}: {
  reference: AgentReferencingWorkflowResponse | AgentAppReferenceResponse
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'app'])
  const { formatTime } = useTimestamp()
  const updatedAt =
    reference.app_updated_at != null
      ? formatTime(
          reference.app_updated_at,
          t(($) => $['roster.dateTimeFormat'], { ns: 'agentRoster' }),
        )
      : t(($) => $['agentDetail.access.workflow.notAvailable'])
  const callerId = 'agent_id' in reference ? reference.agent_id : null

  return (
    <tr className="h-10 border-b border-divider-subtle hover:bg-background-default-hover">
      <td className="px-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <span aria-hidden className="shrink-0">
            <AppIcon
              size="small"
              shape="circle"
              icon={{
                icon_type: reference.app_icon_type,
                icon: reference.app_icon,
                icon_url: reference.app_icon,
                icon_background: reference.app_icon_background,
              }}
            />
          </span>
          <span className="truncate">{reference.app_name}</span>
          {callerId && (
            <span className="shrink-0 system-xs-regular text-text-tertiary">
              {t(($) => $['types.agent'], { ns: 'app' })}
            </span>
          )}
        </div>
      </td>
      <td className="truncate px-3" translate="no">
        {'workflow_version' in reference
          ? reference.workflow_version
          : t(($) => $['agentDetail.access.workflow.notAvailable'])}
      </td>
      <td className="px-3 tabular-nums">
        {'agent_id' in reference
          ? t(($) => $['agentDetail.access.workflow.notAvailable'])
          : t(($) => $['agentDetail.access.workflow.nodeCount'], {
              count: reference.node_ids?.length ?? 0,
            })}
      </td>
      <td className="px-3 tabular-nums" translate="no">
        {updatedAt}
      </td>
      <td className="px-3">
        <Link
          href={getReferencedAppPath(reference.app_id, callerId)}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-0.5 rounded-sm text-text-secondary hover:text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        >
          {callerId
            ? t(($) => $['agentDetail.sections.configure'])
            : t(($) => $['agentDetail.access.workflow.openInStudio'])}
          <span className="sr-only">{reference.app_name}</span>
          <span aria-hidden className="i-ri-external-link-line size-4" />
        </Link>
      </td>
    </tr>
  )
}

function WorkflowAccessStateRow({ children }: { children: ReactNode }) {
  return (
    <tr className="h-20 border-b border-divider-subtle">
      <td
        colSpan={workflowTableColSpan}
        aria-live="polite"
        className="px-3 text-center text-text-tertiary"
      >
        {children}
      </td>
    </tr>
  )
}
