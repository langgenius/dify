import type {
  AgentCallCandidateRef,
  CallTargetReferenceStatus,
} from '@dify/contracts/api/console/agent/types.gen'
import type { PopoverHandle } from '@langgenius/dify-ui/popover'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { CallAgentAvatar, ExternalCallAgentBadge } from './agent-presentation'
import { useCallAgentPresentation } from './use-agent-presentation'

export function CallAgentRow({
  target,
  reference,
  picker,
  disabled,
  onRemove,
}: {
  target: AgentCallCandidateRef
  reference?: CallTargetReferenceStatus
  picker?: PopoverHandle<AgentCallCandidateRef>
  disabled: boolean
  onRemove?: (target: AgentCallCandidateRef, trigger: HTMLButtonElement) => void
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'common'])
  const targetName = reference?.name
  const name = targetName ?? t(($) => $['agentDetail.configure.callAgents.unknownAgent'])
  const { role, icon } = useCallAgentPresentation(
    { id: target.agent_id, kind: target.kind },
    targetName,
  )
  const { state } = reference ?? {}
  const statusLabels = {
    deleted: t(($) => $['agentDetail.configure.callAgents.status.deleted']),
    disabled: t(($) => $['external.filters.disabled'], { ns: 'agentRoster' }),
    forbidden: t(($) => $['agentDetail.configure.callAgents.status.forbidden']),
    not_connected: t(($) => $['agentDetail.configure.callAgents.status.notConnected']),
    unpublished: t(($) => $['agentDetail.configure.callAgents.status.unpublished']),
    unavailable: t(($) => $['agentDetail.access.status.unavailable']),
    version_unavailable: t(($) => $['agentDetail.access.status.unavailable']),
  }
  const reason = state && state !== 'available' ? statusLabels[state] : undefined
  const canReplace = picker && (state === 'deleted' || state === 'not_connected')

  return (
    <li className="group flex h-9 min-w-0 items-center gap-1 rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg py-1.5 ps-2 pe-3 shadow-xs shadow-shadow-shadow-3 focus-within:bg-components-panel-on-panel-item-bg-hover hover:bg-components-panel-on-panel-item-bg-hover">
      <div className="flex min-w-0 flex-1 items-center gap-2 py-0.5 pe-1">
        <CallAgentAvatar kind={target.kind} icon={icon} compact />
        <div className="flex min-w-0 items-center gap-1">
          <span className="truncate system-sm-medium text-text-primary" title={name}>
            {name}
          </span>
          {target.kind === 'external' && <ExternalCallAgentBadge />}
        </div>
      </div>
      {reason ? (
        <span
          className={cn(
            'flex min-w-0 shrink-0 items-center gap-1 system-xs-regular text-text-tertiary',
            canReplace && 'group-focus-within:hidden group-hover:hidden',
          )}
        >
          <span className="flex size-3.5 shrink-0 items-center justify-center">
            <StatusDot status="warning" />
          </span>
          {reason}
        </span>
      ) : (
        role && (
          <span
            className="max-w-1/2 truncate system-xs-regular text-text-tertiary group-hover:hidden"
            title={role}
          >
            {role}
          </span>
        )
      )}
      {onRemove && (
        <div className="pointer-events-none -ms-1 flex w-0 shrink-0 items-center justify-end gap-2 overflow-visible opacity-0 group-focus-within:pointer-events-auto group-focus-within:ms-1 group-focus-within:w-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:ms-1 group-hover:w-auto group-hover:opacity-100">
          {canReplace && (
            <PopoverTrigger
              handle={picker}
              payload={target}
              render={
                <Button
                  variant="ghost"
                  size="small"
                  className="text-text-tertiary"
                  disabled={disabled}
                />
              }
            >
              {t(($) => $['agentDetail.configure.callAgents.selectAgent'])}
            </PopoverTrigger>
          )}
          <Tooltip>
            <TooltipTrigger
              render={
                <IconButton
                  size="md"
                  tone="destructive"
                  aria-label={t(($) => $['agentDetail.configure.callAgents.remove'], { name })}
                  disabled={disabled}
                  onClick={(event) => onRemove(target, event.currentTarget)}
                >
                  <span aria-hidden className="i-ri-delete-bin-line size-4" />
                </IconButton>
              }
            />
            <TooltipContent>{t(($) => $['operation.remove'], { ns: 'common' })}</TooltipContent>
          </Tooltip>
        </div>
      )}
    </li>
  )
}
