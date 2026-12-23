import type { NodeProps } from '../../types'
import type { AgentV2NodeType } from './types'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { useUpdateNodeInternals } from 'reactflow'
import AppIcon from '@/app/components/base/app-icon'
import {
  getQuotaLockedConsoleResourceDetails,
  isQuotaLockedConsoleResource,
} from '@/features/subscription-downgrade/locked-resource-error'
import { NodeBranches } from '../_base/components/branch-list/node-branches'
import { SettingItem } from '../_base/components/setting-item'
import { useAgentRosterDetail } from './hooks'
import { hasInlineAgentBinding, hasValidRosterAgentBinding } from './types'

function UnavailableAgentBar({ className }: { className: string }) {
  return (
    <span
      aria-hidden
      // oxlint-disable-next-line dify/no-handwritten-skeleton -- Stands for an agent that cannot be shown; nothing is loading.
      className={cn('shrink-0 bg-text-quaternary/20', className)}
    />
  )
}

function AgentNodeModel({
  data,
  agent,
  isPending,
}: {
  data: AgentV2NodeType
  agent?: NonNullable<AppIconProps['icon']> & { name: string }
  isPending: boolean
}) {
  const { t } = useTranslation(['workflow', 'workflowAgent'])

  return (
    <div className="flex flex-col gap-0.5 py-1">
      <div className="px-2.5 py-0.5 system-2xs-medium-uppercase text-text-tertiary">
        {t(($) => $['nodes.agent.roster.label'], { ns: 'workflow' })}
      </div>
      <div className="px-2.5">
        <div className="flex min-w-0 items-center gap-1 rounded-lg bg-workflow-block-parma-bg p-1">
          {hasInlineAgentBinding(data) ? (
            <>
              <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-background-default-burn text-text-tertiary">
                <span aria-hidden className="i-custom-vender-agent-v2-configure h-3.5 w-3" />
              </span>
              <div className="flex min-w-0 flex-1 flex-col justify-center">
                <div className="truncate system-xs-regular text-text-secondary">
                  {t(($) => $['nodes.agent.roster.inlineSetup.name'], { ns: 'workflowAgent' })}
                </div>
                <div className="truncate system-2xs-regular text-text-tertiary">
                  {t(($) => $['nodes.agent.roster.inlineSetup.type'], { ns: 'workflowAgent' })}
                </div>
              </div>
            </>
          ) : agent ? (
            <>
              <AppIcon size="small" icon={agent} />
              <div className="min-w-0 flex-1 truncate system-xs-regular text-text-secondary">
                {agent.name}
              </div>
            </>
          ) : isPending ? (
            <>
              <Skeleton className="size-8 rounded-lg" />
              <SkeletonText className="w-20 system-xs-regular" />
            </>
          ) : (
            <>
              <UnavailableAgentBar className="size-8 rounded-full" />
              <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                <UnavailableAgentBar className="h-2 w-20 rounded-xs" />
                <UnavailableAgentBar className="h-2 w-14 rounded-xs" />
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export function AgentV2Node(props: NodeProps<AgentV2NodeType>) {
  const { id, data } = props
  const updateNodeInternals = useUpdateNodeInternals()
  useEffect(() => {
    updateNodeInternals(id)
  }, [id, data.agent_output_routes, updateNodeInternals])
  const { t } = useTranslation(['workflow', 'workflowAgent'])
  const hasValidAgent = hasValidRosterAgentBinding(data)
  const isInlineAgent = hasInlineAgentBinding(data)
  const rosterAgentId =
    data.agent_binding?.binding_type === 'roster_agent' ? data.agent_binding.agent_id : undefined
  const rosterAgentQuery = useAgentRosterDetail(rosterAgentId)
  const lockedAgent = rosterAgentId
    ? getQuotaLockedConsoleResourceDetails(rosterAgentQuery.error, 'agent_disabled', rosterAgentId)
    : undefined
  const isLockedAgent =
    isQuotaLockedConsoleResource(rosterAgentQuery.error) &&
    rosterAgentQuery.error.code === 'agent_disabled'
  const agent =
    lockedAgent ??
    (rosterAgentQuery.data && { ...rosterAgentQuery.data, icon_url: rosterAgentQuery.data.icon }) ??
    (isLockedAgent ? { name: data.title } : undefined)

  if (isInlineAgent || hasValidAgent)
    return (
      <>
        <AgentNodeModel data={data} agent={agent} isPending={rosterAgentQuery.isPending} />
        {data.agent_output_routes?.enabled && (
          <div className="px-3 pb-2">
            <NodeBranches
              node={props}
              branches={(data.agent_output_routes.routes ?? []).map((route) => ({
                ...route,
                name: route.name ?? '',
              }))}
              defaultLabel={(index) =>
                t(($) => $['nodes.agent.outputRoutes.route'], { ns: 'workflow', index })
              }
            />
          </div>
        )}
      </>
    )

  return (
    <div className="mb-1 space-y-1 px-3">
      <SettingItem
        label={t(($) => $['nodes.agent.roster.label'], { ns: 'workflow' })}
        status={hasValidAgent ? undefined : 'error'}
        tooltip={
          hasValidAgent
            ? undefined
            : t(($) => $['errorMsg.fieldRequired'], {
                ns: 'workflow',
                field: t(($) => $['nodes.agent.roster.label'], { ns: 'workflow' }),
              })
        }
      >
        {rosterAgentQuery.data?.name}
      </SettingItem>
    </div>
  )
}
