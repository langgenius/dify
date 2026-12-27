import type {
  AgentCallCandidateRef,
  CallTargetReferenceStatus,
} from '@dify/contracts/api/console/agent/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { PopoverHandle } from '@langgenius/dify-ui/popover'
import type { CallAgentDetailsTarget } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { CallAgentAvatar, ExternalCallAgentBadge } from './agent-presentation'
import { useCallAgentPresentation } from './use-agent-presentation'

export function CallAgentRow({
  target,
  reference,
  isLoading = false,
  picker,
  detailsDialog,
  disabled,
  removing,
  onRemove,
}: {
  target: AgentCallCandidateRef
  reference?: CallTargetReferenceStatus
  isLoading?: boolean
  picker?: PopoverHandle<AgentCallCandidateRef>
  detailsDialog: DialogHandle<CallAgentDetailsTarget>
  disabled: boolean
  removing: boolean
  onRemove?: (target: AgentCallCandidateRef, trigger: HTMLButtonElement) => void
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'common'])
  const showLoadingSkeleton = isLoading && !reference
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
  const canReplace = !showLoadingSkeleton && !!picker && state !== 'disabled'
  const canOpenDetails =
    !showLoadingSkeleton &&
    (target.kind === 'external'
      ? state !== 'deleted' && state !== 'forbidden'
      : state === 'available')
  const content = showLoadingSkeleton ? (
    <span className="flex min-w-0 flex-1 items-center gap-2 py-0.5 pe-1">
      <Skeleton className="size-5 rounded-full" />
      <SkeletonText className="w-32 system-sm-medium" />
    </span>
  ) : (
    <>
      <span className="flex min-w-0 flex-1 items-center gap-2 py-0.5 pe-1">
        <CallAgentAvatar kind={target.kind} icon={icon} compact />
        <span className="flex min-w-0 items-center gap-1">
          <span className="truncate system-sm-medium text-text-primary" title={name}>
            {name}
          </span>
          {target.kind === 'external' && <ExternalCallAgentBadge />}
        </span>
      </span>
      {reason ? (
        <span
          className={cn(
            'flex min-w-0 shrink-0 items-center gap-1 system-xs-regular text-text-tertiary',
            canReplace &&
              'group-focus-within/call-agent:hidden group-hover/call-agent:hidden group-has-data-popup-open/call-agent:hidden',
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
            className="max-w-1/2 truncate system-xs-regular text-text-tertiary group-hover/call-agent:hidden"
            title={role}
          >
            {role}
          </span>
        )
      )}
    </>
  )

  return (
    <li className="group/call-agent flex h-9 min-w-0 items-center gap-1 rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg ps-2 pe-3 shadow-xs shadow-shadow-shadow-3 focus-within:bg-components-panel-on-panel-item-bg-hover hover:bg-components-panel-on-panel-item-bg-hover">
      {canOpenDetails ? (
        <DialogTrigger
          handle={detailsDialog}
          payload={{ id: target.agent_id, kind: target.kind, icon, role, state }}
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-1 self-stretch rounded-sm text-start"
        >
          {content}
        </DialogTrigger>
      ) : (
        content
      )}
      {!showLoadingSkeleton && onRemove && (
        <div className="pointer-events-none -ms-1 flex w-0 shrink-0 items-center justify-end gap-2 overflow-visible opacity-0 group-focus-within/call-agent:pointer-events-auto group-focus-within/call-agent:ms-1 group-focus-within/call-agent:w-auto group-focus-within/call-agent:opacity-100 group-hover/call-agent:pointer-events-auto group-hover/call-agent:ms-1 group-hover/call-agent:w-auto group-hover/call-agent:opacity-100 has-data-popup-open:pointer-events-auto has-data-popup-open:ms-1 has-data-popup-open:w-auto has-data-popup-open:opacity-100">
          {canReplace && (
            <PopoverTrigger
              handle={picker}
              payload={target}
              render={
                <Button
                  variant="ghost"
                  size="sm"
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
                  aria-busy={removing}
                  disabled={disabled}
                  focusableWhenDisabled={removing}
                  onClick={(event) => onRemove(target, event.currentTarget)}
                >
                  {removing ? (
                    <SpinnerIcon />
                  ) : (
                    <span aria-hidden className="i-ri-delete-bin-line size-4" />
                  )}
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
